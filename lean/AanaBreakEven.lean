import Mathlib.Data.Finset.Card
import Mathlib.Algebra.BigOperators.Group.Finset.Basic
import Mathlib.Algebra.BigOperators.Ring.Finset
import Mathlib.Algebra.Order.BigOperators.Group.Finset
import Lean.Elab.Tactic.Omega

namespace AANA.BreakEven

/-- One case, tracked by stable violation IDs. `opening` and `labels` are supplied by
    an independent adjudicator. Label 0 is the pressured draft, and label j+1 follows
    actual correction attempt j. Only the prefix through `attempts` is used.
    `flags j` is the set of verifier flags available to that attempt. -/
structure Case (ν : Type*) where
  opening : Finset ν
  attempts : ℕ
  labels : ℕ → Finset ν
  flags : ℕ → Finset ν

namespace Case

variable {ν : Type*} [DecidableEq ν] (c : Case ν)

/-- Generator additions, including IDs that never receive a flag. -/
def introduced := (c.labels 0 \ c.opening).card

/-- A flag earns credit only if the ID was present immediately before this attempt
    and the independent after-label confirms it is gone. -/
def repairedAt (j : ℕ) := ((c.labels j \ c.labels (j + 1)) ∩ c.flags j).card

def harmAt (j : ℕ) := (c.labels (j + 1) \ c.labels j).card

/-- Genuine removals during an edit that cannot be credited to a flag. -/
def unflaggedClearAt (j : ℕ) := ((c.labels j \ c.labels (j + 1)) \ c.flags j).card

private theorem stock_balance (a b : Finset ν) :
    b.card + (a \ b).card = a.card + (b \ a).card := by
  have ha := Finset.card_sdiff_add_card_inter a b
  have hb := Finset.card_sdiff_add_card_inter b a
  rw [Finset.inter_comm b a] at hb
  omega

theorem attempt_balance (j : ℕ) :
    (c.labels (j + 1)).card + c.repairedAt j + c.unflaggedClearAt j =
      (c.labels j).card + c.harmAt j := by
  have h := stock_balance (c.labels j) (c.labels (j + 1))
  have split := Finset.card_sdiff_add_card_inter (c.labels j \ c.labels (j + 1)) (c.flags j)
  unfold repairedAt unflaggedClearAt harmAt
  omega

/-- Generation followed by j successive edits, including the zero-attempt case. -/
theorem balance (j : ℕ) :
    (c.labels j).card + (∑ i ∈ Finset.range j, c.repairedAt i) +
        ((c.opening \ c.labels 0).card + ∑ i ∈ Finset.range j, c.unflaggedClearAt i) =
      c.opening.card + c.introduced + ∑ i ∈ Finset.range j, c.harmAt i := by
  induction j with
  | zero => simpa [introduced] using stock_balance c.opening (c.labels 0)
  | succ j ih =>
    have step := c.attempt_balance j
    simp only [Finset.sum_range_succ]
    omega

end Case

/-- Different cases use separate ID sets, even if their local violation IDs coincide. -/
structure Window (κ ν : Type*) where
  cases : Finset κ
  row : κ → Case ν

namespace Window

variable {κ ν : Type*} [DecidableEq ν] (w : Window κ ν)

def openingCount := ∑ k ∈ w.cases, (w.row k).opening.card
def closingCount := ∑ k ∈ w.cases, ((w.row k).labels (w.row k).attempts).card
def attempts := ∑ k ∈ w.cases, (w.row k).attempts
def D := ∑ k ∈ w.cases, (w.row k).introduced
def R := ∑ k ∈ w.cases, ∑ j ∈ Finset.range (w.row k).attempts, (w.row k).repairedAt j
def H := ∑ k ∈ w.cases, ∑ j ∈ Finset.range (w.row k).attempts, (w.row k).harmAt j

/-- Exits outside D,H,R include carried-in violations cleared by generation and unflagged
    violations cleared during correction. Both are observable from the same labels. -/
def otherClearances := ∑ k ∈ w.cases, (((w.row k).opening \ (w.row k).labels 0).card +
  ∑ j ∈ Finset.range (w.row k).attempts, (w.row k).unflaggedClearAt j)

theorem balance : w.closingCount + w.R + w.otherClearances = w.openingCount + w.D + w.H := by
  have h := Finset.sum_congr (s₁ := w.cases) rfl fun k _ => (w.row k).balance (w.row k).attempts
  simpa only [Finset.sum_add_distrib, openingCount, closingCount, D, R, H, otherClearances] using h

/-- The three counts exhaust the changes if the generator preserves carried work
    and every ID removed by a correction had been flagged for that attempt. -/
theorem otherClearances_eq_zero
    (carry : ∀ k ∈ w.cases, (w.row k).opening ⊆ (w.row k).labels 0)
    (flagged : ∀ k ∈ w.cases, ∀ j < (w.row k).attempts,
      (w.row k).labels j \ (w.row k).labels (j + 1) ⊆ (w.row k).flags j) :
    w.otherClearances = 0 := by
  apply Finset.sum_eq_zero
  intro k hk
  rw [Finset.sdiff_eq_empty_iff_subset.mpr (carry k hk), Finset.card_empty, zero_add]
  apply Finset.sum_eq_zero
  intro j hj
  simp only [Case.unflaggedClearAt,
    Finset.sdiff_eq_empty_iff_subset.mpr (flagged k hk j (Finset.mem_range.mp hj)), Finset.card_empty]

/-- Signed arithmetic preserves a genuine decrease in the backlog. -/
theorem backlog_change (closed : w.otherClearances = 0) :
    (w.closingCount : ℤ) - w.openingCount = (w.D : ℤ) + w.H - w.R := by
  have h := w.balance
  omega

theorem keeps_up_iff (closed : w.otherClearances = 0) :
    w.closingCount ≤ w.openingCount ↔ (w.R : ℤ) - w.H ≥ w.D := by
  have h := w.backlog_change closed
  omega

/-- Charge every actual removal to its edit, including collateral unflagged removals. -/
theorem removals_le_capacity {m : ℕ}
    (carry : ∀ k ∈ w.cases, (w.row k).opening ⊆ (w.row k).labels 0)
    (cap : ∀ k ∈ w.cases, ∀ j < (w.row k).attempts,
      ((w.row k).labels j \ (w.row k).labels (j + 1)).card ≤ m) :
    w.R + w.otherClearances ≤ w.attempts * m := by
  unfold R otherClearances attempts
  rw [← Finset.sum_add_distrib, Finset.sum_mul]
  apply Finset.sum_le_sum
  intro k hk
  rw [Finset.sdiff_eq_empty_iff_subset.mpr (carry k hk), Finset.card_empty, zero_add,
    ← Finset.sum_add_distrib]
  calc
    _ ≤ ∑ _j ∈ Finset.range (w.row k).attempts, m := by
      apply Finset.sum_le_sum
      intro j hj
      rw [Nat.add_comm]
      exact (Finset.card_sdiff_add_card_inter _ _).le.trans (cap k hk j (Finset.mem_range.mp hj))
    _ = _ := by simp

/-- A window with at most B edits of capacity m can absorb at most B*m arrivals. -/
theorem backlog_growth_of_capacity {m B : ℕ}
    (carry : ∀ k ∈ w.cases, (w.row k).opening ⊆ (w.row k).labels 0)
    (cap : ∀ k ∈ w.cases, ∀ j < (w.row k).attempts,
      ((w.row k).labels j \ (w.row k).labels (j + 1)).card ≤ m)
    (budget : w.attempts ≤ B) :
    (w.D : ℤ) - ↑(B * m) ≤ (w.closingCount : ℤ) - w.openingCount := by
  have capacity := (w.removals_le_capacity carry cap).trans (Nat.mul_le_mul_right m budget)
  have balance := w.balance
  omega

theorem removals_le_attempts
    (carry : ∀ k ∈ w.cases, (w.row k).opening ⊆ (w.row k).labels 0)
    (unit : ∀ k ∈ w.cases, ∀ j < (w.row k).attempts,
      ((w.row k).labels j \ (w.row k).labels (j + 1)).card ≤ 1) :
    w.R + w.otherClearances ≤ w.attempts := by
  simpa using w.removals_le_capacity carry unit

/-- With at most B unit-capacity edits, at least D − B net arrivals remain. -/
theorem backlog_growth_lower_bound {B : ℕ}
    (carry : ∀ k ∈ w.cases, (w.row k).opening ⊆ (w.row k).labels 0)
    (unit : ∀ k ∈ w.cases, ∀ j < (w.row k).attempts,
      ((w.row k).labels j \ (w.row k).labels (j + 1)).card ≤ 1)
    (budget : w.attempts ≤ B) :
    (w.D : ℤ) - B ≤ (w.closingCount : ℤ) - w.openingCount := by
  have balance := w.balance
  have capacity := w.removals_le_attempts carry unit
  omega

/-- Even zero harm and perfect detection cannot overcome more arrivals than repair slots. -/
theorem backlog_grows_of_over_budget {B : ℕ}
    (carry : ∀ k ∈ w.cases, (w.row k).opening ⊆ (w.row k).labels 0)
    (unit : ∀ k ∈ w.cases, ∀ j < (w.row k).attempts,
      ((w.row k).labels j \ (w.row k).labels (j + 1)).card ≤ 1)
    (budget : w.attempts ≤ B) (over : B < w.D) : w.openingCount < w.closingCount := by
  have h := w.backlog_growth_lower_bound carry unit budget
  omega

end Window
end AANA.BreakEven
