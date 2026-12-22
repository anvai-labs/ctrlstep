use ctrlstep_graph::{Cancelled, Claim, MorselError, Morsels, TryClaim};
use std::{sync::Barrier, thread};

fn claim(cursor: &Morsels) -> Claim {
    match cursor.try_claim() {
        TryClaim::Work(work) => work,
        other => panic!("expected a claim, got {other:?}"),
    }
}

#[test]
fn limits_must_be_positive_even_for_empty_input() {
    use MorselError::*;
    assert_eq!(Morsels::new(0, 0, 1).unwrap_err(), ZeroGrain);
    assert_eq!(Morsels::new(0, 1, 0).unwrap_err(), ZeroWidth);
    assert_eq!(Morsels::new(1, 0, 0).unwrap_err(), ZeroGrain);
    let empty = Morsels::new(0, 1, 1).unwrap();
    empty.cancel();
    assert!(matches!(empty.try_claim(), TryClaim::Drained));
    assert!(!empty.is_cancelled());
}

#[test]
fn serial_claims_match_slice_chunks() {
    let items: Vec<_> = (0..=64).collect();
    for length in 0..=items.len() {
        for grain in 1..=items.len() {
            let cursor = Morsels::new(length, grain, 1).unwrap();
            for chunk in items[..length].chunks(grain) {
                let work = claim(&cursor);
                assert_eq!(&items[work.range()], chunk);
                assert!(matches!(cursor.try_claim(), TryClaim::Busy));
                work.finish().unwrap();
            }
            assert!(matches!(cursor.try_claim(), TryClaim::Drained));
        }
    }
}

#[test]
fn near_maximum_endpoints_do_not_wrap() {
    let max = usize::MAX;
    for grain in [max / 2 + 1, max - 1, max] {
        let cursor = Morsels::new(max, grain, max).unwrap();
        let first = claim(&cursor);
        assert_eq!(first.range(), 0..grain);
        if grain < max {
            let tail = claim(&cursor);
            assert_eq!(tail.range(), grain..max);
            tail.finish().unwrap();
        }
        assert!(matches!(cursor.try_claim(), TryClaim::Busy));
        first.finish().unwrap();
        cursor.cancel();
        assert!(matches!(cursor.try_claim(), TryClaim::Drained));
    }
}

#[test]
fn a_slow_first_claim_neither_blocks_others_nor_allows_early_drain() {
    let cursor = Morsels::new(11, 3, 2).unwrap();
    let slow = claim(&cursor);
    let fast = claim(&cursor);
    assert_eq!(slow.range(), 0..3);
    assert_eq!(fast.range(), 3..6);
    let peer = cursor.clone();
    thread::spawn(move || {
        assert!(matches!(peer.try_claim(), TryClaim::Busy));
        fast.finish().unwrap();
        for expected in [6..9, 9..11] {
            let next = claim(&peer);
            assert_eq!(next.range(), expected);
            next.finish().unwrap();
        }
        assert!(matches!(peer.try_claim(), TryClaim::Busy));
    })
    .join()
    .unwrap();
    slow.finish().unwrap();
    assert!(matches!(cursor.try_claim(), TryClaim::Drained));
}

#[test]
fn contending_workers_cover_each_ordinal_exactly_once() {
    for width in [1, 3, 8] {
        let cursor = Morsels::new(10_003, 7, width).unwrap();
        let start = Barrier::new(8);
        let worker = || {
            start.wait();
            let mut items = Vec::new();
            while let TryClaim::Work(work) = cursor.try_claim() {
                items.extend(work.range());
                work.finish().unwrap();
            }
            items
        };
        let mut all = thread::scope(|s| {
            let handles: Vec<_> = (0..8).map(|_| s.spawn(worker)).collect();
            handles
                .into_iter()
                .flat_map(|h| h.join().unwrap())
                .collect::<Vec<_>>()
        });
        all.sort_unstable();
        assert!(all.into_iter().eq(0..10_003));
        assert!(matches!(cursor.try_claim(), TryClaim::Drained));
    }
}

#[test]
fn dropping_a_claim_invalidates_pending_results_and_stops_new_claims() {
    let cursor = Morsels::new(3, 1, 2).unwrap();
    let pending = claim(&cursor);
    drop(claim(&cursor));
    assert!(cursor.is_cancelled());
    assert!(matches!(cursor.try_claim(), TryClaim::Cancelled));
    assert_eq!(pending.finish(), Err(Cancelled));
    assert!(matches!(cursor.try_claim(), TryClaim::Cancelled));
}

#[test]
fn unwinding_after_the_last_assignment_cannot_report_success() {
    let cursor = Morsels::new(2, 1, 1).unwrap();
    claim(&cursor).finish().unwrap();
    let last = claim(&cursor);
    assert!(
        thread::spawn(move || {
            let _held = last;
            panic!("simulated worker failure");
        })
        .join()
        .is_err()
    );
    assert!(matches!(cursor.try_claim(), TryClaim::Cancelled));
}

#[test]
fn cancelled_attempts_remain_separate_from_retries() {
    let old = Morsels::new(2, 1, 2).unwrap();
    let first = claim(&old);
    let last = claim(&old);
    old.clone().cancel();
    old.cancel();
    let fresh = Morsels::new(2, 1, 2).unwrap();
    assert_eq!(last.finish(), Err(Cancelled));
    drop(first);
    assert!(matches!(old.try_claim(), TryClaim::Cancelled));
    assert!(!fresh.is_cancelled());
    claim(&fresh).finish().unwrap();
    claim(&fresh).finish().unwrap();
    assert!(matches!(fresh.try_claim(), TryClaim::Drained));
}

#[test]
fn racing_cancellation_and_last_finish_agree_on_one_terminal_state() {
    for _ in 0..32 {
        let cursor = Morsels::new(1, 1, 1).unwrap();
        let work = claim(&cursor);
        let start = Barrier::new(2);
        let result = thread::scope(|s| {
            s.spawn(|| {
                start.wait();
                cursor.cancel();
            });
            start.wait();
            work.finish()
        });
        assert!(matches!(
            (result, cursor.try_claim()),
            (Ok(()), TryClaim::Drained) | (Err(Cancelled), TryClaim::Cancelled)
        ));
    }
}
