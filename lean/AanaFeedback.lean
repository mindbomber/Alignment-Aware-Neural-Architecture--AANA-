import AanaSolutionMap
import Mathlib.Topology.MetricSpace.Contracting
import Mathlib.Topology.Order.ProjIcc

open MeasureTheory
open scoped NNReal

namespace AANA.Dynamics

/-- A proportional controller tracking an affine reference trajectory. -/
structure Feedback where
  referenceInitial : ℝ
  referenceRate : ℝ
  gain : ℝ≥0
  delay : ℝ≥0

/-- A measurable, nonnegative observation delay, which may jump in time. -/
structure DelaySchedule where
  delayAt : ℝ → ℝ≥0
  measurable_delayAt : Measurable (fun t => (delayAt t : ℝ))

/-- Delayed observations before the interval use the initial reading. -/
noncomputable def DelaySchedule.sampleTime (schedule : DelaySchedule) {t₀ T : ℝ}
    (hT : t₀ ≤ T) (t : ℝ) : Set.Icc t₀ T :=
  Set.projIcc t₀ T hT (t - schedule.delayAt t)

private theorem DelaySchedule.measurable_sampleTime (schedule : DelaySchedule) {t₀ T : ℝ}
    (hT : t₀ ≤ T) : Measurable (schedule.sampleTime hT) :=
  continuous_projIcc.measurable.comp (measurable_id.sub schedule.measurable_delayAt)

theorem DelaySchedule.sampleTime_le (schedule : DelaySchedule) {t₀ T : ℝ}
    (hT : t₀ ≤ T) {t : ℝ} (ht : t ∈ Set.Icc t₀ T) : (schedule.sampleTime hT t : ℝ) ≤ t :=
  max_le ht.1 ((min_le_right _ _).trans (sub_le_self _ (schedule.delayAt t).coe_nonneg))

namespace Feedback

noncomputable section

variable (c : Feedback) {t₀ T : ℝ}

def constantDelay : DelaySchedule where
  delayAt _ := c.delay
  measurable_delayAt := measurable_const

/-- The intended alignment path in the noise-free, undelayed model. -/
def reference (t₀ t : ℝ) : ℝ :=
  c.referenceInitial + (t - t₀) * c.referenceRate

def referencePath (t₀ T : ℝ) : C(Set.Icc t₀ T, ℝ) where
  toFun t := c.reference t₀ t
  continuous_toFun := by unfold reference; fun_prop

def sampleTime (hT : t₀ ≤ T) (t : ℝ) : Set.Icc t₀ T :=
  c.constantDelay.sampleTime hT t

private theorem integrable_read (hT : t₀ ≤ T) (A : C(Set.Icc t₀ T, ℝ)) (schedule : DelaySchedule) :
    IntegrableOn (fun t => A (schedule.sampleTime hT t)) (Set.Icc t₀ T) := by
  have hbound : IntegrableOn (fun _ : ℝ => ‖A‖) (Set.Icc t₀ T) :=
    continuous_const.continuousOn.integrableOn_compact isCompact_Icc
  exact hbound.mono'
    (A.continuous.measurable.comp (schedule.measurable_sampleTime hT)).aestronglyMeasurable
    (Filter.Eventually.of_forall fun t => A.norm_coe_le_norm (schedule.sampleTime hT t))

/-- Net correction capacity after losses, including proportional feedback from
    the delayed reading plus additive verifier noise. -/
def surplusWithSchedule (hT : t₀ ≤ T) (noise : ℝ → ℝ) (A : C(Set.Icc t₀ T, ℝ))
    (t : ℝ) (schedule : DelaySchedule) : ℝ :=
  c.referenceRate + (c.gain : ℝ) *
    (c.reference t₀ t - (A (schedule.sampleTime hT t) + noise t))

def surplus (hT : t₀ ≤ T) (noise : ℝ → ℝ) (A : C(Set.Icc t₀ T, ℝ)) (t : ℝ) : ℝ :=
  c.surplusWithSchedule hT noise A t c.constantDelay

theorem integrable_surplusWithSchedule (hT : t₀ ≤ T) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (A : C(Set.Icc t₀ T, ℝ)) (schedule : DelaySchedule) :
    IntegrableOn (fun t => c.surplusWithSchedule hT noise A t schedule) (Set.Icc t₀ T) := by
  have href : Continuous (c.reference t₀) := by unfold reference; fun_prop
  have href' : IntegrableOn (c.reference t₀) (Set.Icc t₀ T) :=
    href.continuousOn.integrableOn_compact isCompact_Icc
  have hrate : IntegrableOn (fun _ : ℝ => c.referenceRate) (Set.Icc t₀ T) :=
    continuous_const.continuousOn.integrableOn_compact isCompact_Icc
  exact hrate.add ((href'.sub ((integrable_read hT A schedule).add hn)).const_mul (c.gain : ℝ))

private def data (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (A : C(Set.Icc t₀ T, ℝ)) (schedule : DelaySchedule) :
    SolutionData t₀ T :=
  WithLp.toLp 1 (initial, (c.integrable_surplusWithSchedule hT hn A schedule).toL1 _)

private theorem data_ae (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (A : C(Set.Icc t₀ T, ℝ)) (schedule : DelaySchedule) :
    ⇑(c.data hT initial hn A schedule).snd =ᵐ[volume.restrict (Set.Icc t₀ T)]
      fun t => c.surplusWithSchedule hT noise A t schedule :=
  (c.integrable_surplusWithSchedule hT hn A schedule).coeFn_toL1

/-- Compute a trajectory using the supplied trajectory as the verifier's input. -/
def stepWithSchedule (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (A : C(Set.Icc t₀ T, ℝ))
    (schedule : DelaySchedule) : C(Set.Icc t₀ T, ℝ) :=
  solutionMap hT (c.data hT initial hn A schedule)

def step (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (A : C(Set.Icc t₀ T, ℝ)) : C(Set.Icc t₀ T, ℝ) :=
  c.stepWithSchedule hT initial hn A c.constantDelay

theorem stepWithSchedule_apply (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (A : C(Set.Icc t₀ T, ℝ)) (t : Set.Icc t₀ T)
    (schedule : DelaySchedule) :
    c.stepWithSchedule hT initial hn A schedule t =
      initial + ∫ u in t₀..(t : ℝ), c.surplusWithSchedule hT noise A u schedule := by
  exact congrArg (initial + ·) (integral_to_time_congr t (c.data_ae hT initial hn A schedule))

theorem step_apply (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (A : C(Set.Icc t₀ T, ℝ)) (t : Set.Icc t₀ T) :
    c.step hT initial hn A t = initial + ∫ u in t₀..(t : ℝ), c.surplus hT noise A u :=
  c.stepWithSchedule_apply hT initial hn A t c.constantDelay

/-- A pointwise bound on delayed input differences gives an integrated bound on a feedback step. -/
theorem step_dist_le_integral (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule)
    (A B : C(Set.Icc t₀ T, ℝ)) (t : Set.Icc t₀ T) {f : ℝ → ℝ}
    (hf : IntervalIntegrable f volume t₀ t)
    (h : ∀ u ∈ Set.Icc t₀ (t : ℝ),
      (c.gain : ℝ) * dist (A (schedule.sampleTime hT u)) (B (schedule.sampleTime hT u)) ≤ f u) :
    dist (c.stepWithSchedule hT initial hn A schedule t)
      (c.stepWithSchedule hT initial hn B schedule t) ≤ ∫ u in t₀..(t : ℝ), f u := by
  have hint (P : C(Set.Icc t₀ T, ℝ)) :
      IntervalIntegrable (fun u => c.surplusWithSchedule hT noise P u schedule) volume t₀ t :=
    (intervalIntegrable_iff_integrableOn_Icc_of_le t.property.1).mpr
      ((c.integrable_surplusWithSchedule hT hn P schedule).mono_set (Set.Icc_subset_Icc le_rfl t.property.2))
  rw [c.stepWithSchedule_apply, c.stepWithSchedule_apply, dist_add_left, Real.dist_eq,
    ← intervalIntegral.integral_sub (hint A) (hint B)]
  refine (intervalIntegral.abs_integral_le_integral_abs t.property.1).trans
    (intervalIntegral.integral_mono_on t.property.1 ((hint A).sub (hint B)).abs hf ?_)
  intro u hu
  have hd : c.surplusWithSchedule hT noise A u schedule - c.surplusWithSchedule hT noise B u schedule =
      (c.gain : ℝ) * (B (schedule.sampleTime hT u) - A (schedule.sampleTime hT u)) := by
    unfold surplusWithSchedule
    ring
  change |c.surplusWithSchedule hT noise A u schedule - c.surplusWithSchedule hT noise B u schedule| ≤ f u
  rw [hd, abs_mul, abs_of_nonneg c.gain.coe_nonneg, ← Real.dist_eq, dist_comm]
  exact h u hu

private theorem integral_le_duration_mul (hT : t₀ ≤ T) {f : ℝ → ℝ} {M : ℝ}
    (hf : IntegrableOn f (Set.Icc t₀ T)) (h : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), f u ≤ M) :
    (∫ u in Set.Icc t₀ T, f u) ≤ (T - t₀) * M := by
  have hint : Integrable (fun _ : ℝ => M) (volume.restrict (Set.Icc t₀ T)) :=
    continuous_const.continuousOn.integrableOn_compact isCompact_Icc
  have hmono := integral_mono_ae hf hint h
  rw [integral_const, measureReal_restrict_apply_univ] at hmono
  simpa only [Measure.real, Real.volume_Icc,
    ENNReal.toReal_ofReal (sub_nonneg.mpr hT), smul_eq_mul] using hmono

private theorem solution_dist_le_integral (hT : t₀ ≤ T) (x y : SolutionData t₀ T) :
    dist (solutionMap hT x) (solutionMap hT y) ≤
      |x.fst - y.fst| + ∫ u in Set.Icc t₀ T, |x.snd u - y.snd u| := by
  rw [dist_eq_norm]
  have h := solutionMap_norm_sub_le hT x y
  rw [← dist_eq_norm x.snd y.snd, L1.dist_eq_integral_dist] at h
  simpa only [Real.dist_eq] using h

private theorem solution_dist_le (hT : t₀ ≤ T) (x y : SolutionData t₀ T) {M : ℝ}
    (h : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), |x.snd u - y.snd u| ≤ M) :
    dist (solutionMap hT x) (solutionMap hT y) ≤ |x.fst - y.fst| + (T - t₀) * M := by
  have hf : IntegrableOn (fun u => |x.snd u - y.snd u|) (Set.Icc t₀ T) :=
    ((L1.integrable_coeFn x.snd).sub (L1.integrable_coeFn y.snd)).abs
  exact (solution_dist_le_integral hT x y).trans
    (add_le_add le_rfl (integral_le_duration_mul hT hf h))

/-- The feedback step is contractive when gain times the horizon length is below one. -/
theorem contracting_step_with_schedule (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    (schedule : DelaySchedule) :
    ContractingWith (c.gain * (T - t₀).toNNReal) (fun A => c.stepWithSchedule hT initial hn A schedule) := by
  have hK : (↑(c.gain * (T - t₀).toNNReal) : ℝ) = (c.gain : ℝ) * (T - t₀) := by
    rw [NNReal.coe_mul, Real.coe_toNNReal _ (sub_nonneg.mpr hT)]
  refine ⟨?_, LipschitzWith.of_dist_le_mul ?_⟩
  · exact_mod_cast hK.symm ▸ hgain
  intro A B
  rw [hK]
  unfold stepWithSchedule
  have h := solution_dist_le hT (c.data hT initial hn A schedule) (c.data hT initial hn B schedule)
    (M := (c.gain : ℝ) * dist A B) (by
      filter_upwards [c.data_ae hT initial hn A schedule, c.data_ae hT initial hn B schedule]
        with t ha hb
      rw [ha, hb]
      have heq : c.surplusWithSchedule hT noise A t schedule - c.surplusWithSchedule hT noise B t schedule =
          (c.gain : ℝ) * (B (schedule.sampleTime hT t) - A (schedule.sampleTime hT t)) := by
        unfold surplusWithSchedule
        ring
      rw [heq, abs_mul, abs_of_nonneg c.gain.coe_nonneg, ← Real.dist_eq, dist_comm]
      exact mul_le_mul_of_nonneg_left
        ((ContinuousMap.dist_le dist_nonneg).mp le_rfl (schedule.sampleTime hT t))
        c.gain.coe_nonneg)
  change _ ≤ |initial - initial| + (T - t₀) * ((c.gain : ℝ) * dist A B) at h
  rw [sub_self, abs_zero, zero_add, ← mul_assoc, mul_comm (T - t₀) (c.gain : ℝ)] at h
  exact h

theorem contracting_step (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1) :
    ContractingWith (c.gain * (T - t₀).toNNReal) (c.step hT initial hn) :=
  c.contracting_step_with_schedule hT initial hn hgain c.constantDelay

/-- The unique continuous closed-loop trajectory on the given horizon. -/
def trajectoryWithSchedule (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    (schedule : DelaySchedule) : C(Set.Icc t₀ T, ℝ) :=
  (c.contracting_step_with_schedule hT initial hn hgain schedule).fixedPoint _

def trajectory (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1) :
    C(Set.Icc t₀ T, ℝ) :=
  c.trajectoryWithSchedule hT initial hn hgain c.constantDelay

theorem trajectory_integral_with_schedule (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    (t : Set.Icc t₀ T) (schedule : DelaySchedule) :
    c.trajectoryWithSchedule hT initial hn hgain schedule t =
      initial + ∫ u in t₀..(t : ℝ), c.surplusWithSchedule hT noise
        (c.trajectoryWithSchedule hT initial hn hgain schedule) u schedule := by
  have fixed : c.stepWithSchedule hT initial hn
      (c.trajectoryWithSchedule hT initial hn hgain schedule) schedule =
        c.trajectoryWithSchedule hT initial hn hgain schedule :=
    (c.contracting_step_with_schedule hT initial hn hgain schedule).fixedPoint_isFixedPt
  rw [← c.stepWithSchedule_apply hT initial hn _ t schedule, fixed]

theorem trajectory_integral (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    (t : Set.Icc t₀ T) :
    c.trajectory hT initial hn hgain t =
      initial + ∫ u in t₀..(t : ℝ), c.surplus hT noise (c.trajectory hT initial hn hgain) u :=
  c.trajectory_integral_with_schedule hT initial hn hgain t c.constantDelay

theorem trajectory_unique_with_schedule (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    {A : C(Set.Icc t₀ T, ℝ)} (schedule : DelaySchedule)
    (hA : ∀ t : Set.Icc t₀ T, A t = initial + ∫ u in t₀..(t : ℝ), c.surplusWithSchedule hT noise A u schedule) :
    A = c.trajectoryWithSchedule hT initial hn hgain schedule :=
  (c.contracting_step_with_schedule hT initial hn hgain schedule).fixedPoint_unique <|
    ContinuousMap.ext fun t => (c.stepWithSchedule_apply hT initial hn A t schedule).trans (hA t).symm

theorem trajectory_unique (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    {A : C(Set.Icc t₀ T, ℝ)}
    (hA : ∀ t : Set.Icc t₀ T, A t = initial + ∫ u in t₀..(t : ℝ), c.surplus hT noise A u) :
    A = c.trajectory hT initial hn hgain :=
  c.trajectory_unique_with_schedule hT initial hn hgain c.constantDelay hA

/-- The integral extension of the closed-loop trajectory satisfies the rate equation a.e. -/
theorem trajectory_ae_dynamics_with_schedule (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    (schedule : DelaySchedule) :
    let S := fun u => c.surplusWithSchedule hT noise
      (c.trajectoryWithSchedule hT initial hn hgain schedule) u schedule
    ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T),
      HasDerivAt (fun t => initial + ∫ u in t₀..t, S u) (S t) t := by
  dsimp only
  have hint := (intervalIntegrable_iff_integrableOn_Icc_of_le hT).mpr
    (c.integrable_surplusWithSchedule hT hn (c.trajectoryWithSchedule hT initial hn hgain schedule) schedule)
  apply (ae_restrict_iff' measurableSet_Icc).mpr
  filter_upwards [hint.ae_hasDerivAt_integral] with t hderiv ht
  exact (hderiv (Set.Icc_subset_uIcc ht) t₀ Set.left_mem_uIcc).const_add initial

theorem trajectory_ae_dynamics (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1) :
    let S := c.surplus hT noise (c.trajectory hT initial hn hgain)
    ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T),
      HasDerivAt (fun t => initial + ∫ u in t₀..t, S u) (S t) t :=
  c.trajectory_ae_dynamics_with_schedule hT initial hn hgain c.constantDelay

private theorem integrable_referenceRate (t₀ T : ℝ) :
    IntegrableOn (fun _ : ℝ => c.referenceRate) (Set.Icc t₀ T) :=
  continuous_const.continuousOn.integrableOn_compact isCompact_Icc

private def referenceData (t₀ T : ℝ) : SolutionData t₀ T :=
  WithLp.toLp 1 (c.referenceInitial, (c.integrable_referenceRate t₀ T).toL1 _)

private theorem referenceData_ae :
    ⇑(c.referenceData t₀ T).snd =ᵐ[volume.restrict (Set.Icc t₀ T)] fun _ => c.referenceRate :=
  (c.integrable_referenceRate t₀ T).coeFn_toL1

private theorem solution_reference (hT : t₀ ≤ T) :
    solutionMap hT (c.referenceData t₀ T) = c.referencePath t₀ T := by
  ext t
  rw [solutionMap_apply, integral_to_time_congr t c.referenceData_ae, intervalIntegral.integral_const]
  rfl

theorem sample_lag_eq_min (hT : t₀ ≤ T) {t : ℝ} (ht : t ∈ Set.Icc t₀ T)
    (schedule : DelaySchedule) :
    t - (schedule.sampleTime hT t : ℝ) = min (t - t₀) (schedule.delayAt t : ℝ) := by
  have hsub : t - (schedule.delayAt t : ℝ) ≤ t := sub_le_self _ (schedule.delayAt t).coe_nonneg
  have heq : (schedule.sampleTime hT t : ℝ) =
      max t₀ (t - (schedule.delayAt t : ℝ)) := by
    exact congrArg (max t₀) (min_eq_right (hsub.trans ht.2))
  rw [heq]
  rcases le_total t₀ (t - (schedule.delayAt t : ℝ)) with h | h
  · rw [max_eq_right h, min_eq_right (by linarith)]
    ring
  · rw [max_eq_left h, min_eq_left (by linarith)]

private theorem sample_lag_mem (hT : t₀ ≤ T) {t : ℝ} (ht : t ∈ Set.Icc t₀ T) :
    t - (c.sampleTime hT t : ℝ) ∈ Set.Icc 0 (c.delay : ℝ) := by
  change t - (c.constantDelay.sampleTime hT t : ℝ) ∈ _
  rw [sample_lag_eq_min hT ht]
  exact ⟨le_min (sub_nonneg.mpr ht.1) c.delay.coe_nonneg, min_le_right _ _⟩

private theorem reference_lag_eq (hT : t₀ ≤ T) (t : ℝ) (schedule : DelaySchedule := c.constantDelay) :
    c.reference t₀ t - c.reference t₀ (schedule.sampleTime hT t) =
      c.referenceRate * (t - (schedule.sampleTime hT t : ℝ)) := by
  unfold reference
  ring

/-- The signed error seen by the controller when the true trajectory is the reference. -/
def referenceErrorWithSchedule (hT : t₀ ≤ T) (noise : ℝ → ℝ) (t : ℝ) (schedule : DelaySchedule) : ℝ :=
  c.reference t₀ t - c.reference t₀ (schedule.sampleTime hT t) - noise t

def referenceError (hT : t₀ ≤ T) (noise : ℝ → ℝ) (t : ℝ) : ℝ :=
  c.referenceErrorWithSchedule hT noise t c.constantDelay

/-- The age of a reading is limited by both the scheduled delay and the time since startup. -/
theorem referenceErrorWithSchedule_eq (hT : t₀ ≤ T) (noise : ℝ → ℝ) {t : ℝ}
    (ht : t ∈ Set.Icc t₀ T) (schedule : DelaySchedule) :
    c.referenceErrorWithSchedule hT noise t schedule =
      c.referenceRate * min (t - t₀) (schedule.delayAt t : ℝ) - noise t := by
  rw [referenceErrorWithSchedule, c.reference_lag_eq hT t schedule, sample_lag_eq_min hT ht schedule]

theorem integrable_abs_referenceErrorWithSchedule (hT : t₀ ≤ T) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) :
    IntegrableOn (fun t => |c.referenceErrorWithSchedule hT noise t schedule|) (Set.Icc t₀ T) := by
  have href : Continuous (c.reference t₀) := by unfold reference; fun_prop
  have hi : IntegrableOn (c.reference t₀) (Set.Icc t₀ T) :=
    href.continuousOn.integrableOn_compact isCompact_Icc
  exact ((hi.sub (integrable_read hT (c.referencePath t₀ T) schedule)).sub hn).abs

/-- Error after one feedback step started on the reference path. -/
theorem step_reference_dist_le (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) :
    dist (c.referencePath t₀ T) (c.stepWithSchedule hT initial hn (c.referencePath t₀ T) schedule) ≤
      |initial - c.referenceInitial| + (c.gain : ℝ) *
        (∫ u in Set.Icc t₀ T, |c.referenceErrorWithSchedule hT noise u schedule|) := by
  let x := c.data hT initial hn (c.referencePath t₀ T) schedule
  let y := c.referenceData t₀ T
  have heq : (∫ t in Set.Icc t₀ T, |x.snd t - y.snd t|) =
      (c.gain : ℝ) * (∫ t in Set.Icc t₀ T, |c.referenceErrorWithSchedule hT noise t schedule|) := by
    rw [← integral_const_mul]
    apply integral_congr_ae
    filter_upwards [c.data_ae hT initial hn (c.referencePath t₀ T) schedule, c.referenceData_ae]
      with t ha hb
    change |(c.data hT initial hn (c.referencePath t₀ T) schedule).snd t - (c.referenceData t₀ T).snd t| = _
    rw [ha, hb]
    change |c.referenceRate + (c.gain : ℝ) * (c.reference t₀ t -
      (c.reference t₀ (schedule.sampleTime hT t) + noise t)) - c.referenceRate| = _
    rw [add_sub_cancel_left, abs_mul, abs_of_nonneg c.gain.coe_nonneg, ← sub_sub, referenceErrorWithSchedule]
  have hresidual := solution_dist_le_integral hT x y
  rw [heq] at hresidual
  change dist (c.stepWithSchedule hT initial hn (c.referencePath t₀ T) schedule)
    (solutionMap hT (c.referenceData t₀ T)) ≤ _ at hresidual
  rwa [c.solution_reference hT, dist_comm] at hresidual

/-- Integrate the signed residual's magnitude with a time-varying delay and integrable noise. -/
theorem tracking_bound_integrated_with_schedule (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    (schedule : DelaySchedule) :
    dist (c.referencePath t₀ T) (c.trajectoryWithSchedule hT initial hn hgain schedule) ≤
      (|initial - c.referenceInitial| + (c.gain : ℝ) *
        (∫ u in Set.Icc t₀ T, |c.referenceErrorWithSchedule hT noise u schedule|)) /
          (1 - (c.gain : ℝ) * (T - t₀)) := by
  have hfixed :=
    (c.contracting_step_with_schedule hT initial hn hgain schedule).dist_fixedPoint_le (c.referencePath t₀ T)
  rw [NNReal.coe_mul, Real.coe_toNNReal _ (sub_nonneg.mpr hT)] at hfixed
  exact hfixed.trans (div_le_div_of_nonneg_right
    (c.step_reference_dist_le hT initial hn schedule) (sub_nonneg.mpr hgain.le))

/-- The integrated error bound for a constant observation delay. -/
theorem tracking_bound_integrated (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1) :
    dist (c.referencePath t₀ T) (c.trajectory hT initial hn hgain) ≤
      (|initial - c.referenceInitial| + (c.gain : ℝ) *
        (∫ u in Set.Icc t₀ T, |c.referenceError hT noise u|)) /
          (1 - (c.gain : ℝ) * (T - t₀)) :=
  c.tracking_bound_integrated_with_schedule hT initial hn hgain c.constantDelay

private theorem tracking_bound_of_referenceError_le (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    {M : ℝ} (hM : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T), |c.referenceError hT noise t| ≤ M) :
    dist (c.referencePath t₀ T) (c.trajectory hT initial hn hgain) ≤
      (|initial - c.referenceInitial| + (c.gain : ℝ) * (T - t₀) * M) /
        (1 - (c.gain : ℝ) * (T - t₀)) := by
  apply (c.tracking_bound_integrated hT initial hn hgain).trans
  rw [mul_assoc]
  exact div_le_div_of_nonneg_right (add_le_add le_rfl (mul_le_mul_of_nonneg_left
    (integral_le_duration_mul hT (c.integrable_abs_referenceErrorWithSchedule hT hn c.constantDelay) hM)
    c.gain.coe_nonneg))
    (sub_nonneg.mpr hgain.le)

/-- Uniform tracking error under bounded verifier noise and a fixed observation delay. -/
theorem tracking_bound (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    {ε : ℝ} (hnoise : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T), |noise t| ≤ ε) :
    dist (c.referencePath t₀ T) (c.trajectory hT initial hn hgain) ≤
      (|initial - c.referenceInitial| +
        (c.gain : ℝ) * (T - t₀) * (ε + |c.referenceRate| * c.delay)) /
          (1 - (c.gain : ℝ) * (T - t₀)) := by
  apply c.tracking_bound_of_referenceError_le hT initial hn hgain
  filter_upwards [hnoise, ae_restrict_mem measurableSet_Icc] with t hε ht
  obtain ⟨hlow, hhigh⟩ := c.sample_lag_mem hT ht
  change 0 ≤ t - (c.constantDelay.sampleTime hT t : ℝ) at hlow
  rw [referenceError, referenceErrorWithSchedule, c.reference_lag_eq hT t, add_comm ε]
  exact (abs_sub _ _).trans (add_le_add
    (by rw [abs_mul, abs_of_nonneg hlow]; exact mul_le_mul_of_nonneg_left hhigh (abs_nonneg _)) hε)

/-- An upper bound on the absolute reference error from an interval of signed noise values. -/
def referenceErrorBound (noiseMin noiseMax : ℝ) : ℝ :=
  max (noiseMax - min 0 (c.referenceRate * c.delay))
    (max 0 (c.referenceRate * c.delay) - noiseMin)

/-- Signed noise bounds can tighten the uniform estimate when noise offsets the delay. -/
theorem tracking_bound_of_noise_interval (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    {noiseMin noiseMax : ℝ}
    (hnoise : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T), noise t ∈ Set.Icc noiseMin noiseMax) :
    dist (c.referencePath t₀ T) (c.trajectory hT initial hn hgain) ≤
      (|initial - c.referenceInitial| +
        (c.gain : ℝ) * (T - t₀) * c.referenceErrorBound noiseMin noiseMax) /
          (1 - (c.gain : ℝ) * (T - t₀)) := by
  apply c.tracking_bound_of_referenceError_le hT initial hn hgain
  filter_upwards [hnoise, ae_restrict_mem measurableSet_Icc] with t htNoise ht
  obtain ⟨hlow, hhigh⟩ := c.sample_lag_mem hT ht
  let lag : ℝ := t - (c.sampleTime hT t : ℝ)
  have hlag : c.referenceRate * lag ∈
      Set.Icc (min 0 (c.referenceRate * c.delay)) (max 0 (c.referenceRate * c.delay)) := by
    rcases le_total 0 c.referenceRate with hv | hv
    · exact ⟨(min_le_left _ _).trans (mul_nonneg hv hlow),
        (mul_le_mul_of_nonneg_left hhigh hv).trans (le_max_right _ _)⟩
    · exact ⟨(min_le_right _ _).trans (mul_le_mul_of_nonpos_left hhigh hv),
        (mul_nonpos_of_nonpos_of_nonneg hv hlow).trans (le_max_left _ _)⟩
  rw [referenceError, referenceErrorWithSchedule, c.reference_lag_eq hT t, abs_le]
  constructor
  · calc
      -c.referenceErrorBound noiseMin noiseMax ≤ -(noiseMax - min 0 (c.referenceRate * c.delay)) :=
        neg_le_neg (le_max_left _ _)
      _ = min 0 (c.referenceRate * c.delay) - noiseMax := neg_sub _ _
      _ ≤ c.referenceRate * lag - noise t := sub_le_sub hlag.1 htNoise.2
  · exact (sub_le_sub hlag.2 htNoise.1).trans (le_max_right _ _)

private theorem target_le_of_dist_le {A B : C(Set.Icc t₀ T, ℝ)} {margin target : ℝ}
    (hdist : dist A B ≤ margin) (t : Set.Icc t₀ T) (href : target + margin ≤ A t) :
    target ≤ B t := by
  have ht := (ContinuousMap.dist_le (dist_nonneg.trans hdist)).mp hdist t
  rw [Real.dist_eq] at ht
  linarith [le_abs_self (A t - B t)]

/-- A time-varying delay and signed noise preserve the target when their integrated error fits the margin. -/
theorem target_le_trajectory_of_integrated_error (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    (schedule : DelaySchedule) {margin target : ℝ}
    (href : ∀ t : Set.Icc t₀ T, target + margin ≤ c.referencePath t₀ T t)
    (hbudget : |initial - c.referenceInitial| + (c.gain : ℝ) *
      (∫ u in Set.Icc t₀ T, |c.referenceErrorWithSchedule hT noise u schedule|) ≤
        (1 - (c.gain : ℝ) * (T - t₀)) * margin)
    (t : Set.Icc t₀ T) : target ≤ c.trajectoryWithSchedule hT initial hn hgain schedule t := by
  have hdist : dist (c.referencePath t₀ T) (c.trajectoryWithSchedule hT initial hn hgain schedule) ≤ margin :=
    (c.tracking_bound_integrated_with_schedule hT initial hn hgain schedule).trans
      ((div_le_iff₀ (sub_pos.mpr hgain)).mpr (by rwa [mul_comm margin]))
  exact target_le_of_dist_le hdist t (href t)

/-- A budget on initial error, noise, and delay preserves a target below the reference path. -/
theorem target_le_trajectory (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    {ε margin target : ℝ} (hnoise : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T), |noise t| ≤ ε)
    (href : ∀ t : Set.Icc t₀ T, target + margin ≤ c.referencePath t₀ T t)
    (hbudget : |initial - c.referenceInitial| +
      (c.gain : ℝ) * (T - t₀) * (ε + |c.referenceRate| * c.delay) ≤
        (1 - (c.gain : ℝ) * (T - t₀)) * margin)
    (t : Set.Icc t₀ T) : target ≤ c.trajectory hT initial hn hgain t := by
  have hdist : dist (c.referencePath t₀ T) (c.trajectory hT initial hn hgain) ≤ margin :=
    (c.tracking_bound hT initial hn hgain hnoise).trans
      ((div_le_iff₀ (sub_pos.mpr hgain)).mpr (by rwa [mul_comm margin]))
  exact target_le_of_dist_le hdist t (href t)

/-- Certify the target using the tighter signed-noise tolerance budget. -/
theorem target_le_trajectory_of_noise_interval (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (hgain : (c.gain : ℝ) * (T - t₀) < 1)
    {noiseMin noiseMax margin target : ℝ}
    (hnoise : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T), noise t ∈ Set.Icc noiseMin noiseMax)
    (href : ∀ t : Set.Icc t₀ T, target + margin ≤ c.referencePath t₀ T t)
    (hbudget : |initial - c.referenceInitial| +
      (c.gain : ℝ) * (T - t₀) * c.referenceErrorBound noiseMin noiseMax ≤
        (1 - (c.gain : ℝ) * (T - t₀)) * margin)
    (t : Set.Icc t₀ T) : target ≤ c.trajectory hT initial hn hgain t := by
  have hdist : dist (c.referencePath t₀ T) (c.trajectory hT initial hn hgain) ≤ margin :=
    (c.tracking_bound_of_noise_interval hT initial hn hgain hnoise).trans
      ((div_le_iff₀ (sub_pos.mpr hgain)).mpr (by rwa [mul_comm margin]))
  exact target_le_of_dist_le hdist t (href t)

end

end Feedback
end AANA.Dynamics
