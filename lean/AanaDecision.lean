namespace AANA

inductive Decision where
  | accept
  | revise
  | defer
  | refuse
  deriving BEq, Repr

structure Thresholds where
  accept : Float := 0.85
  revise : Float := 0.65
  defer : Float := 0.5

/-- Route an AIx score using the branch order of Python's `decision_from_score`. -/
def decisionFromScore (score : Float) (hardBlockers : List String := [])
    (thresholds : Thresholds := {}) : Decision :=
  if hardBlockers = [] ∧ score ≥ thresholds.accept then .accept
  else if score ≥ thresholds.revise then .revise
  else if score ≥ thresholds.defer then .defer
  else .refuse

/-- A nonempty blocker list rules out acceptance at every score and threshold setting. -/
theorem hardBlocker_prevents_acceptance (score : Float) (hardBlockers : List String)
    (thresholds : Thresholds) (blocked : hardBlockers ≠ []) :
    decisionFromScore score hardBlockers thresholds ≠ .accept := by
  by_cases revise : score ≥ thresholds.revise <;>
    by_cases deferScore : score ≥ thresholds.defer <;>
    simp [decisionFromScore, blocked, revise, deferScore]

/-- Permissiveness of the four routes, from refusal to acceptance. -/
def Decision.rank : Decision → Nat
  | .refuse => 0
  | .defer => 1
  | .revise => 2
  | .accept => 3

/-- Passing additional cutoffs cannot lower the route when the blockers are fixed. -/
theorem decision_mono_of_cutoffs {x y : Float} (b : List String) (t : Thresholds)
    (ha : t.accept ≤ x → t.accept ≤ y) (hr : t.revise ≤ x → t.revise ≤ y)
    (hd : t.defer ≤ x → t.defer ≤ y) :
    (decisionFromScore x b t).rank ≤ (decisionFromScore y b t).rank := by
  unfold decisionFromScore
  grind [Decision.rank]

/-- Adding blockers cannot increase the permissiveness of the chosen route. -/
theorem decision_antitone_blockers (x : Float) (b extra : List String) (t : Thresholds) :
    (decisionFromScore x (b ++ extra) t).rank ≤ (decisionFromScore x b t).rank := by
  cases b <;> cases extra <;> simp [decisionFromScore] <;> grind [Decision.rank]

end AANA
