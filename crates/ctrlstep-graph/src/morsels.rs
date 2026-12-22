use std::{
    fmt,
    ops::Range,
    sync::{Arc, Mutex, MutexGuard},
};

/// An invalid limit for a finite attempt.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MorselError {
    /// No ordinal could be assigned.
    ZeroGrain,
    /// No claim could be held.
    ZeroWidth,
}

impl fmt::Display for MorselError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::ZeroGrain => "grain must be positive",
            Self::ZeroWidth => "width must be positive",
        })
    }
}

impl std::error::Error for MorselError {}

/// The attempt stopped before this claim could be accepted.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Cancelled;

impl fmt::Display for Cancelled {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("morsel attempt cancelled")
    }
}

impl std::error::Error for Cancelled {}

/// Outcome of one call to [`Morsels::try_claim`].
#[derive(Debug)]
#[must_use = "dropping assigned work cancels the attempt"]
pub enum TryClaim {
    /// The caller now owns this assignment.
    Work(Claim),
    /// All slots are occupied or the last assignments are still outstanding.
    Busy,
    /// Every ordinal finished successfully, including the empty case.
    Drained,
    /// Cancellation or an abandoned claim stopped this attempt.
    Cancelled,
}

#[derive(Debug, Clone, Copy)]
struct State {
    length: usize,
    grain: usize,
    width: usize,
    next: usize,
    outstanding: usize,
    cancelled: bool,
}

impl State {
    fn drained(&self) -> bool {
        !self.cancelled && self.next == self.length && self.outstanding == 0
    }
}

/// One process-local attempt over a finite sequence of ordinals.
///
/// Clones share a single cursor. All transitions use one short mutex
/// critical section. Storage is constant plus one handle per live claim.
/// The host supplies workers, validates results and coordinates retries.
#[derive(Clone)]
pub struct Morsels(Arc<Mutex<State>>);

impl fmt::Debug for Morsels {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        // Release the lock before invoking a caller's formatter.
        let snapshot = *self.lock();
        f.debug_tuple("Morsels").field(&snapshot).finish()
    }
}

impl Morsels {
    /// Start a new attempt over `0..length`. Each claim covers at most
    /// `grain` ordinals and at most `width` claims may coexist.
    ///
    /// # Errors
    ///
    /// Reject zero grain, then zero width, even for an empty input.
    pub fn new(length: usize, grain: usize, width: usize) -> Result<Self, MorselError> {
        if grain == 0 {
            return Err(MorselError::ZeroGrain);
        }
        if width == 0 {
            return Err(MorselError::ZeroWidth);
        }
        Ok(Self(Arc::new(Mutex::new(State {
            length,
            grain,
            width,
            next: 0,
            outstanding: 0,
            cancelled: false,
        }))))
    }

    fn lock(&self) -> MutexGuard<'_, State> {
        self.0.lock().unwrap_or_else(|poisoned| {
            let mut state = poisoned.into_inner();
            state.cancelled = true;
            state
        })
    }

    /// Claim the next nonempty range without waiting for a free slot.
    /// A busy attempt stays unchanged. Only [`TryClaim::Drained`] proves
    /// every claim finished. Both terminal outcomes are permanent.
    pub fn try_claim(&self) -> TryClaim {
        let mut state = self.lock();
        if state.cancelled {
            return TryClaim::Cancelled;
        }
        if state.drained() {
            return TryClaim::Drained;
        }
        if state.outstanding == state.width || state.next == state.length {
            return TryClaim::Busy;
        }
        let start = state.next;
        state.next = start.saturating_add(state.grain).min(state.length);
        state.outstanding += 1;
        TryClaim::Work(Claim {
            owner: self.clone(),
            range: start..state.next,
            finished: false,
        })
    }

    /// Stop new claims and reject subsequent finishes unless already
    /// drained. The host must signal waits and join its own workers.
    pub fn cancel(&self) {
        let mut state = self.lock();
        if !state.drained() {
            state.cancelled = true;
        }
    }

    /// Check for cancellation without claiming work.
    #[must_use]
    pub fn is_cancelled(&self) -> bool {
        self.lock().cancelled
    }
}

/// Exclusive assignment for one attempt. Move it into a worker or finish
/// it locally. Dropping it unfinished, including during panic unwinding,
/// cancels the attempt. Forgetting a claim can prevent drain forever.
#[derive(Debug)]
#[must_use = "dropping an unfinished claim cancels the attempt"]
pub struct Claim {
    owner: Morsels,
    range: Range<usize>,
    finished: bool,
}

impl Claim {
    /// The assigned half-open range in the host's input sequence.
    #[must_use]
    pub fn range(&self) -> Range<usize> {
        self.range.clone()
    }

    /// Release this slot after the host accepts the entire range.
    /// The attempt may still fail on another outstanding claim.
    ///
    /// # Errors
    ///
    /// Returns [`Cancelled`] if the attempt stopped before this finish.
    pub fn finish(mut self) -> Result<(), Cancelled> {
        let mut state = self.owner.lock();
        state.outstanding -= 1;
        self.finished = true;
        if state.cancelled {
            Err(Cancelled)
        } else {
            Ok(())
        }
    }
}

impl Drop for Claim {
    fn drop(&mut self) {
        if !self.finished {
            let mut state = self.owner.lock();
            state.cancelled = true;
            state.outstanding -= 1;
        }
    }
}
