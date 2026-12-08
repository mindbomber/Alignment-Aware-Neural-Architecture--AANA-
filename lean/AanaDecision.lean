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

end AANA
