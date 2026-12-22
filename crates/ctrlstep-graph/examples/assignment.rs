//! Diagnostic comparison. Includes creation and joining of the same number
//! of host threads in both cases. This measures no storage or network I/O.

use ctrlstep_graph::{Morsels, TryClaim};
use std::{hint::black_box, thread, time::Instant};

const COUNT: usize = 4096;
const WIDTH: usize = 4;

fn process(i: usize, skew: bool) -> u64 {
    let rounds = if skew && i.is_multiple_of(16) {
        8192
    } else {
        512
    };
    let mut value = i as u64;
    for j in 0..rounds {
        value = value.wrapping_mul(31).rotate_left(7) ^ j;
    }
    black_box(value)
}

fn measure(grain: Option<usize>, skew: bool) -> (u64, u128) {
    let start = Instant::now();
    let cursor = grain.map(|n| Morsels::new(COUNT, n, WIDTH).unwrap());
    let run = |lane| {
        let mut sum = 0u64;
        let mut consume = |i| sum = sum.wrapping_add(process(i, skew));
        if let Some(ref work) = cursor {
            while let TryClaim::Work(claim) = work.try_claim() {
                claim.range().for_each(&mut consume);
                claim.finish().unwrap();
            }
        } else {
            (lane..COUNT).step_by(WIDTH).for_each(consume);
        }
        sum
    };
    let sum = thread::scope(|scope| {
        let jobs: Vec<_> = (0..WIDTH)
            .map(|lane| scope.spawn(move || run(lane)))
            .collect();
        jobs.into_iter()
            .map(|j| j.join().unwrap())
            .fold(0u64, u64::wrapping_add)
    });
    if let Some(work) = cursor {
        assert!(matches!(work.try_claim(), TryClaim::Drained));
    }
    (sum, start.elapsed().as_nanos())
}

fn main() {
    println!("skew,width,assignment,grain,sample,elapsed_ns,checksum");
    for skew in [false, true] {
        let expected = (0..COUNT)
            .map(|i| process(i, skew))
            .fold(0u64, u64::wrapping_add);
        let mut policies = [None, Some(1), Some(16), Some(128)];
        for sample in 0..=12 {
            for grain in policies {
                let (sum, ns) = measure(grain, skew);
                assert_eq!(sum, expected);
                if sample != 0 {
                    let mode = if grain.is_some() { "claims" } else { "stripes" };
                    println!(
                        "{skew},{WIDTH},{mode},{},{sample},{ns},{sum}",
                        grain.unwrap_or(0)
                    );
                }
            }
            policies.rotate_left(1);
        }
    }
}
