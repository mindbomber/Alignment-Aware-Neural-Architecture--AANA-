import Mathlib.Analysis.Calculus.Deriv.MeanValue
import Mathlib.MeasureTheory.Function.LpSeminorm.LpNorm
import Mathlib.MeasureTheory.Integral.IntervalIntegral.AbsolutelyContinuousFun
import Mathlib.MeasureTheory.Integral.IntervalIntegral.FundThmCalculus
import Mathlib.Tactic.Abel

namespace AANA

/-- The six terms in the dynamics equation, evaluated at a single time. -/
structure Dynamics where
  optimizationPressure : ℝ
  misclassificationRate : ℝ
  feedbackFidelity : ℝ
  irreversibleLoss : ℝ
  correctionCapacity : ℝ
  viableRegionDrift : ℝ

namespace Dynamics

/-- The pressure term π ε (1 − γ). -/
def divergencePressure (s : Dynamics) : ℝ :=
  s.optimizationPressure * s.misclassificationRate * (1 - s.feedbackFidelity)

/-- The correction bound π ε (1 − γ) + Λ + Φ. -/
def requiredCorrection (s : Dynamics) : ℝ :=
  s.divergencePressure + s.irreversibleLoss + s.viableRegionDrift

/-- The signed correction capacity available above the required correction. -/
def correctionSurplus (s : Dynamics) : ℝ :=
  s.correctionCapacity - s.requiredCorrection

/-- The right-hand side of dA/dt = −π ε (1 − γ) − Λ + C − Φ. -/
def alignmentRate (s : Dynamics) : ℝ :=
  -s.divergencePressure - s.irreversibleLoss + s.correctionCapacity - s.viableRegionDrift

theorem alignmentRate_eq_surplus (s : Dynamics) :
    s.alignmentRate = s.correctionCapacity - s.requiredCorrection := by
  unfold alignmentRate requiredCorrection
  abel

/-- At a time when the trajectory follows the dynamics equation and capacity
    meets the bound, its derivative is nonnegative. -/
theorem deriv_nonneg_of_correction_bound (s : Dynamics) {A : ℝ → ℝ} {t : ℝ}
    (dynamics : HasDerivAt A s.alignmentRate t)
    (bound : s.requiredCorrection ≤ s.correctionCapacity) : 0 ≤ deriv A t := by
  rw [dynamics.deriv, alignmentRate_eq_surplus]
  exact sub_nonneg.mpr bound

/-- If the dynamics equation and capacity bound hold throughout a real interval,
    alignment is nondecreasing there. At included endpoints the derivative is
    taken within the interval. The six model terms may all vary with time. -/
theorem monotoneOn_of_correction_bound {I : Set ℝ} (interval : Convex ℝ I)
    (s : ℝ → Dynamics) {A : ℝ → ℝ}
    (dynamics : ∀ t ∈ I, HasDerivWithinAt A (s t).alignmentRate I t)
    (bound : ∀ t ∈ I, (s t).requiredCorrection ≤ (s t).correctionCapacity) :
    MonotoneOn A I := by
  have interiorDynamics (t : ℝ) (ht : t ∈ interior I) : HasDerivAt A (s t).alignmentRate t :=
    (dynamics t (interior_subset ht)).hasDerivAt (mem_interior_iff_mem_nhds.mp ht)
  apply monotoneOn_of_deriv_nonneg interval
  · exact fun t ht => (dynamics t ht).continuousWithinAt
  · exact fun t ht => (interiorDynamics t ht).differentiableAt.differentiableWithinAt
  · exact fun t ht => deriv_nonneg_of_correction_bound (s t) (interiorDynamics t ht)
      (bound t (interior_subset ht))

/-- If correction capacity strictly exceeds the required correction throughout
    an interval where the dynamics equation holds, alignment is strictly increasing. -/
theorem strictMonoOn_of_strict_correction_bound {I : Set ℝ} (interval : Convex ℝ I)
    (s : ℝ → Dynamics) {A : ℝ → ℝ}
    (dynamics : ∀ t ∈ I, HasDerivWithinAt A (s t).alignmentRate I t)
    (bound : ∀ t ∈ I, (s t).requiredCorrection < (s t).correctionCapacity) :
    StrictMonoOn A I := by
  apply strictMonoOn_of_hasDerivWithinAt_pos (f' := fun t => (s t).alignmentRate) interval
  · exact fun t ht => (dynamics t ht).continuousWithinAt
  · exact fun t ht => (dynamics t (interior_subset ht)).mono interior_subset
  · intro t ht
    rw [alignmentRate_eq_surplus]
    exact sub_pos.mpr (bound t (interior_subset ht))

/-- A uniform correction surplus of at least δ gives an alignment gain of at
    least δ times elapsed time. For δ > 0 this gives a positive minimum rate. -/
theorem alignment_gain_of_correction_margin {I : Set ℝ} (interval : Convex ℝ I)
    (s : ℝ → Dynamics) {A : ℝ → ℝ} {δ : ℝ}
    (dynamics : ∀ t ∈ I, HasDerivWithinAt A (s t).alignmentRate I t)
    (margin : ∀ t ∈ I, (s t).requiredCorrection + δ ≤ (s t).correctionCapacity)
    {t₁ t₂ : ℝ} (ht₁ : t₁ ∈ I) (ht₂ : t₂ ∈ I) (ht : t₁ ≤ t₂) :
    δ * (t₂ - t₁) ≤ A t₂ - A t₁ := by
  have interiorDynamics {t : ℝ} (ht : t ∈ interior I) : HasDerivAt A (s t).alignmentRate t :=
    (dynamics t (interior_subset ht)).hasDerivAt (mem_interior_iff_mem_nhds.mp ht)
  refine interval.mul_sub_le_image_sub_of_le_deriv ?_ ?_ ?_ t₁ ht₁ t₂ ht₂ ht
  · exact fun t ht => (dynamics t ht).continuousWithinAt
  · exact fun t ht => (interiorDynamics ht).differentiableAt.differentiableWithinAt
  · intro t ht
    rw [(interiorDynamics ht).deriv, alignmentRate_eq_surplus]
    exact le_sub_iff_add_le'.mpr (margin t (interior_subset ht))

/-- The alignment gain between two interval times is at least the integral
    of any continuous lower bound on the correction surplus. -/
theorem alignment_gain_of_continuous_correction_margin {I : Set ℝ} (interval : Convex ℝ I)
    (s : ℝ → Dynamics) {A δ : ℝ → ℝ} (continuousMargin : ContinuousOn δ I)
    (dynamics : ∀ t ∈ I, HasDerivWithinAt A (s t).alignmentRate I t)
    (margin : ∀ t ∈ I, (s t).requiredCorrection + δ t ≤ (s t).correctionCapacity)
    {t₁ t₂ : ℝ} (ht₁ : t₁ ∈ I) (ht₂ : t₂ ∈ I) (ht : t₁ ≤ t₂) :
    (∫ t in t₁..t₂, δ t) ≤ A t₂ - A t₁ := by
  have segment : Set.Icc t₁ t₂ ⊆ I := interval.ordConnected.out ht₁ ht₂
  have segmentDynamics (t : ℝ) (h : t ∈ Set.Icc t₁ t₂) :
      HasDerivWithinAt A (s t).alignmentRate (Set.Icc t₁ t₂) t :=
    (dynamics t (segment h)).mono segment
  refine intervalIntegral.integral_le_sub_of_hasDeriv_right_of_le
    (g' := fun t => (s t).alignmentRate) ht ?_ ?_ ?_ ?_
  · exact fun t h => (segmentDynamics t h).continuousWithinAt
  · intro t h
    have model := segmentDynamics t (Set.Ioo_subset_Icc_self h)
    exact (model.hasDerivAt (Icc_mem_nhds h.1 h.2)).hasDerivWithinAt
  · exact (continuousMargin.mono segment).integrableOn_Icc
  · intro t h
    change δ t ≤ (s t).alignmentRate
    rw [alignmentRate_eq_surplus]
    exact le_sub_iff_add_le'.mpr (margin t (segment (Set.Ioo_subset_Icc_self h)))

/-- If the dynamics equation holds throughout an interval, integrability of
    the surplus on every closed subinterval suffices for the exact gain formula. -/
theorem alignment_gain_eq_integral_of_integrable_surplus {I : Set ℝ} (interval : Convex ℝ I)
    (s : ℝ → Dynamics) {A : ℝ → ℝ}
    (dynamics : ∀ t ∈ I, HasDerivWithinAt A (s t).alignmentRate I t)
    (integrableSurplus : ∀ a b : ℝ, Set.Icc a b ⊆ I →
      MeasureTheory.IntegrableOn (fun t => (s t).correctionCapacity - (s t).requiredCorrection)
        (Set.Icc a b))
    {t₁ t₂ : ℝ} (ht₁ : t₁ ∈ I) (ht₂ : t₂ ∈ I) (ht : t₁ ≤ t₂) :
    A t₂ - A t₁ = ∫ t in t₁..t₂, (s t).correctionCapacity - (s t).requiredCorrection := by
  have segment : Set.Icc t₁ t₂ ⊆ I := interval.ordConnected.out ht₁ ht₂
  symm
  apply intervalIntegral.integral_eq_sub_of_hasDerivAt_of_le ht
  · exact fun t h => ((dynamics t (segment h)).mono segment).continuousWithinAt
  · intro t h
    have model := (dynamics t (segment (Set.Ioo_subset_Icc_self h))).mono segment
    simpa only [alignmentRate_eq_surplus] using model.hasDerivAt (Icc_mem_nhds h.1 h.2)
  · exact (intervalIntegrable_iff_integrableOn_Icc_of_le ht).2 (integrableSurplus t₁ t₂ segment)

/-- Alignment change equals the integral of the correction surplus when the
    surplus is continuous on the interval and the trajectory follows the dynamics. -/
theorem alignment_gain_eq_integral_of_continuous_surplus {I : Set ℝ} (interval : Convex ℝ I)
    (s : ℝ → Dynamics) {A : ℝ → ℝ}
    (dynamics : ∀ t ∈ I, HasDerivWithinAt A (s t).alignmentRate I t)
    (continuousSurplus : ContinuousOn (fun t => (s t).correctionCapacity - (s t).requiredCorrection) I)
    {t₁ t₂ : ℝ} (ht₁ : t₁ ∈ I) (ht₂ : t₂ ∈ I) (ht : t₁ ≤ t₂) :
    A t₂ - A t₁ = ∫ t in t₁..t₂, (s t).correctionCapacity - (s t).requiredCorrection :=
  alignment_gain_eq_integral_of_integrable_surplus interval s dynamics
    (fun _ _ segment => (continuousSurplus.mono segment).integrableOn_Icc) ht₁ ht₂ ht

open MeasureTheory in
/-- For alignment absolutely continuous on each closed subinterval, the dynamics
    equation almost everywhere suffices for the exact change between any two times. -/
theorem alignment_gain_eq_integral_of_ae_dynamics {I : Set ℝ} (interval : Convex ℝ I)
    (s : ℝ → Dynamics) {A : ℝ → ℝ}
    (ac : ∀ a b : ℝ, Set.uIcc a b ⊆ I → AbsolutelyContinuousOnInterval A a b)
    (dynamics : ∀ᵐ t ∂volume.restrict I, HasDerivAt A (s t).alignmentRate t)
    {t₁ t₂ : ℝ} (ht₁ : t₁ ∈ I) (ht₂ : t₂ ∈ I) (ht : t₁ ≤ t₂) :
    A t₂ - A t₁ = ∫ t in t₁..t₂, (s t).correctionCapacity - (s t).requiredCorrection := by
  have segment : Set.uIcc t₁ t₂ ⊆ I := by
    rw [Set.uIcc_of_le ht]
    exact interval.ordConnected.out ht₁ ht₂
  rw [← (ac t₁ t₂ segment).integral_deriv_eq_sub]
  apply intervalIntegral.integral_congr_ae
  filter_upwards [ae_imp_of_ae_restrict dynamics] with t model h
  exact (model (segment (Set.uIoc_subset_uIcc h))).deriv.trans (s t).alignmentRate_eq_surplus

/-- Adding a constant on the interval preserves every distance in the
    definition of absolute continuity. Values outside the interval are arbitrary. -/
theorem ac_of_eq_const_add_on {F G : ℝ → ℝ} {a b k : ℝ}
    (hG : AbsolutelyContinuousOnInterval G a b)
    (hF : ∀ t ∈ Set.uIcc a b, F t = k + G t) : AbsolutelyContinuousOnInterval F a b := by
  rw [absolutelyContinuousOnInterval_iff] at hG ⊢
  intro ε hε
  obtain ⟨η, hη, estimate⟩ := hG ε hε
  refine ⟨η, hη, fun E hE hlen => ?_⟩
  calc
    _ = ∑ i ∈ Finset.range E.1, dist (G (E.2 i).1) (G (E.2 i).2) := by
      apply Finset.sum_congr rfl
      intro i hi
      rw [hF _ (hE.1 i hi).1, hF _ (hE.1 i hi).2, dist_add_left]
    _ < ε := estimate E hE hlen

open MeasureTheory in
/-- An integral representation based at a single time gives absolute continuity
    on every closed subinterval and the AANA dynamics equation a.e. on the whole interval. -/
theorem ac_and_ae_dynamics_of_integral_representation {I : Set ℝ} (interval : Convex ℝ I)
    (s : ℝ → Dynamics) {A : ℝ → ℝ} {t₀ : ℝ} (ht₀ : t₀ ∈ I)
    (integrableSurplus : ∀ a b : ℝ, Set.Icc a b ⊆ I →
      IntegrableOn (fun t => (s t).correctionCapacity - (s t).requiredCorrection) (Set.Icc a b))
    (representation : ∀ t ∈ I, A t = A t₀ +
      ∫ u in t₀..t, (s u).correctionCapacity - (s u).requiredCorrection) :
    (∀ a b : ℝ, Set.uIcc a b ⊆ I → AbsolutelyContinuousOnInterval A a b) ∧
      (∀ᵐ t ∂volume.restrict I, HasDerivAt A (s t).alignmentRate t) := by
  let S := fun t => (s t).correctionCapacity - (s t).requiredCorrection
  have integrable {a b : ℝ} (ha : a ∈ I) (hb : b ∈ I) : IntervalIntegrable S volume a b :=
    (integrableSurplus _ _ (interval.ordConnected.uIcc_subset ha hb)).intervalIntegrable
  have increment {a t : ℝ} (ha : a ∈ I) (ht : t ∈ I) : A t = A a + ∫ u in a..t, S u := by
    rw [representation t ht, representation a ha, add_assoc,
      intervalIntegral.integral_add_adjacent_intervals (integrable ht₀ ha) (integrable ha ht)]
  constructor
  · intro a b segment
    have ha := segment Set.left_mem_uIcc
    have hb := segment Set.right_mem_uIcc
    apply ac_of_eq_const_add_on
      ((integrable ha hb).absolutelyContinuousOnInterval_intervalIntegral Set.left_mem_uIcc)
    exact fun t ht => increment ha (segment ht)
  · apply ae_restrict_of_ae_restrict_inter_Ioo
    intro a b ha hb hab
    apply ae_restrict_of_ae_restrict_of_subset Set.inter_subset_right
    apply (ae_restrict_iff' measurableSet_Ioo).2
    filter_upwards [(integrable ha hb).ae_hasDerivAt_integral] with t hderiv ht
    have ht' := Set.Icc_subset_uIcc (Set.Ioo_subset_Icc_self ht)
    rw [alignmentRate_eq_surplus]
    apply ((hderiv ht' a Set.left_mem_uIcc).const_add (A a)).congr_of_eventuallyEq
    filter_upwards [Icc_mem_nhds ht.1 ht.2] with u hu
    exact increment ha (interval.ordConnected.out ha hb hu)

open MeasureTheory in
/-- For locally integrable surplus, the a.e. dynamics of a locally absolutely
    continuous trajectory are equivalent to its integral formula from one fixed time. -/
theorem ac_and_ae_dynamics_iff_integral_representation {I : Set ℝ} (interval : Convex ℝ I)
    (s : ℝ → Dynamics) {A : ℝ → ℝ} {t₀ : ℝ} (ht₀ : t₀ ∈ I)
    (integrableSurplus : LocallyIntegrableOn
      (fun t => (s t).correctionCapacity - (s t).requiredCorrection) I) :
    ((∀ a b : ℝ, Set.uIcc a b ⊆ I → AbsolutelyContinuousOnInterval A a b) ∧
      (∀ᵐ t ∂volume.restrict I, HasDerivAt A (s t).alignmentRate t)) ↔
    ∀ t ∈ I, A t = A t₀ + ∫ u in t₀..t, (s u).correctionCapacity - (s u).requiredCorrection := by
  constructor
  · rintro ⟨ac, dynamics⟩ t ht
    rcases le_total t₀ t with h | h
    · rw [← alignment_gain_eq_integral_of_ae_dynamics interval s ac dynamics ht₀ ht h]
      abel
    · rw [intervalIntegral.integral_symm t t₀,
        ← alignment_gain_eq_integral_of_ae_dynamics interval s ac dynamics ht ht₀ h]
      abel
  · exact ac_and_ae_dynamics_of_integral_representation interval s ht₀
      (fun _ _ segment => integrableSurplus.integrableOn_compact_subset segment isCompact_Icc)

open MeasureTheory in
/-- A prescribed initial value and a locally integrable correction surplus determine
    exactly one trajectory on the interval. Absolute continuity and derivatives are
    stated using a real-line representative of that interval function. -/
theorem existsUnique_alignment_trajectory {I : Set ℝ} (interval : Convex ℝ I)
    (s : ℝ → Dynamics) {t₀ : ℝ} (ht₀ : t₀ ∈ I) (A₀ : ℝ)
    (integrableSurplus : LocallyIntegrableOn
      (fun t => (s t).correctionCapacity - (s t).requiredCorrection) I) :
    ∃! trajectory : I → ℝ, ∃ A : ℝ → ℝ,
      trajectory = I.restrict A ∧ A t₀ = A₀ ∧
      (∀ a b : ℝ, Set.uIcc a b ⊆ I → AbsolutelyContinuousOnInterval A a b) ∧
      (∀ᵐ t ∂volume.restrict I, HasDerivAt A (s t).alignmentRate t) := by
  let A (t : ℝ) := A₀ + ∫ u in t₀..t, (s u).correctionCapacity - (s u).requiredCorrection
  have initial : A t₀ = A₀ := by simp [A]
  refine ⟨I.restrict A, ⟨A, rfl, initial, ?_⟩, ?_⟩
  · apply (ac_and_ae_dynamics_iff_integral_representation interval s ht₀ integrableSurplus).mpr
    intro t _
    rw [initial]
  · rintro _ ⟨B, rfl, initialB, solutionB⟩
    funext t
    have repr := (ac_and_ae_dynamics_iff_integral_representation interval s ht₀ integrableSurplus).mp
      solutionB t t.property
    simpa only [initialB] using repr

open MeasureTheory in
/-- At any forward time, the trajectory difference is bounded by the initial
    difference plus the integrated absolute difference of the correction surpluses. -/
theorem trajectory_stability {I : Set ℝ} (interval : Convex ℝ I)
    (s₁ s₂ : ℝ → Dynamics) {A₁ A₂ : ℝ → ℝ}
    (ac₁ : ∀ a b : ℝ, Set.uIcc a b ⊆ I → AbsolutelyContinuousOnInterval A₁ a b)
    (ac₂ : ∀ a b : ℝ, Set.uIcc a b ⊆ I → AbsolutelyContinuousOnInterval A₂ a b)
    (dynamics₁ : ∀ᵐ u ∂volume.restrict I, HasDerivAt A₁ (s₁ u).alignmentRate u)
    (dynamics₂ : ∀ᵐ u ∂volume.restrict I, HasDerivAt A₂ (s₂ u).alignmentRate u)
    {t₀ t : ℝ} (ht₀ : t₀ ∈ I) (ht : t ∈ I) (forward : t₀ ≤ t) :
    |A₁ t - A₂ t| ≤ |A₁ t₀ - A₂ t₀| +
      ∫ u in t₀..t, |(s₁ u).correctionSurplus - (s₂ u).correctionSurplus| := by
  have segment := interval.ordConnected.uIcc_subset ht₀ ht
  have acGap := (ac₁ t₀ t segment).sub (ac₂ t₀ t segment)
  have gain : (A₁ t - A₂ t) - (A₁ t₀ - A₂ t₀) =
      ∫ u in t₀..t, (s₁ u).correctionSurplus - (s₂ u).correctionSurplus := calc
    _ = ∫ u in t₀..t, deriv (A₁ - A₂) u := acGap.integral_deriv_eq_sub.symm
    _ = _ := by
      apply intervalIntegral.integral_congr_ae
      filter_upwards [ae_imp_of_ae_restrict dynamics₁, ae_imp_of_ae_restrict dynamics₂]
        with u h₁ h₂ hu
      have hI := segment (Set.uIoc_subset_uIcc hu)
      simpa only [alignmentRate_eq_surplus, correctionSurplus] using ((h₁ hI).sub (h₂ hI)).deriv
  rw [sub_eq_iff_eq_add'.mp gain]
  exact (abs_add_le _ _).trans
    (add_le_add le_rfl (intervalIntegral.abs_integral_le_integral_abs forward))

open MeasureTheory in
/-- A locally absolutely continuous alignment trajectory satisfying the dynamics a.e. on `I`. -/
structure IsTrajectoryOn (I : Set ℝ) (s : ℝ → Dynamics) (A : ℝ → ℝ) : Prop where
  ac : ∀ a b : ℝ, Set.uIcc a b ⊆ I → AbsolutelyContinuousOnInterval A a b
  dynamics : ∀ᵐ t ∂volume.restrict I, HasDerivAt A (s t).alignmentRate t

open MeasureTheory in
private theorem IsTrajectoryOn.integrableOn_surplus {t₀ T : ℝ} (hT : t₀ ≤ T)
    {s : ℝ → Dynamics} {A : ℝ → ℝ} (h : IsTrajectoryOn (Set.Icc t₀ T) s A) :
    IntegrableOn (fun u => (s u).correctionSurplus) (Set.Icc t₀ T) := by
  have ac := h.ac t₀ T (by rw [Set.uIcc_of_le hT])
  have hint := (intervalIntegrable_iff_integrableOn_Icc_of_le hT).mp ac.intervalIntegrable_deriv
  exact hint.congr (h.dynamics.mono fun u hu => hu.deriv.trans (s u).alignmentRate_eq_surplus)

open MeasureTheory in
/-- On a closed time interval, the supremum of the trajectory error is bounded
    by the initial error plus the L¹ norm of the surplus error on that same interval. -/
theorem uniform_trajectory_stability {t₀ T : ℝ} (hT : t₀ ≤ T)
    {s₁ s₂ : ℝ → Dynamics} {A₁ A₂ : ℝ → ℝ}
    (h₁ : IsTrajectoryOn (Set.Icc t₀ T) s₁ A₁) (h₂ : IsTrajectoryOn (Set.Icc t₀ T) s₂ A₂) :
    sSup ((fun t => |A₁ t - A₂ t|) '' Set.Icc t₀ T) ≤ |A₁ t₀ - A₂ t₀| +
      lpNorm (fun u => (s₁ u).correctionSurplus - (s₂ u).correctionSurplus) 1
        (volume.restrict (Set.Icc t₀ T)) := by
  let d := fun u => (s₁ u).correctionSurplus - (s₂ u).correctionSurplus
  have hd : IntegrableOn d (Set.Icc t₀ T) :=
    (h₁.integrableOn_surplus hT).sub (h₂.integrableOn_surplus hT)
  have norm_eq : lpNorm d 1 (volume.restrict (Set.Icc t₀ T)) = ∫ u in t₀..T, |d u| := by
    rw [lpNorm_one_eq_integral_norm hd.aestronglyMeasurable, intervalIntegral.integral_of_le hT,
      ← integral_Icc_eq_integral_Ioc]
    simp only [Real.norm_eq_abs]
  refine csSup_le ((Set.nonempty_Icc.mpr hT).image _) ?_
  rintro _ ⟨t, ht, rfl⟩
  have pointwise := trajectory_stability (convex_Icc (𝕜 := ℝ) t₀ T) s₁ s₂
    h₁.ac h₂.ac h₁.dynamics h₂.dynamics (Set.left_mem_Icc.mpr hT) ht ht.1
  apply pointwise.trans
  apply add_le_add le_rfl
  change (∫ u in t₀..t, |d u|) ≤ lpNorm d 1 _
  rw [norm_eq]
  exact intervalIntegral.integral_mono_interval le_rfl ht.1 ht.2
    (Filter.Eventually.of_forall fun u => abs_nonneg (d u))
    ((intervalIntegrable_iff_integrableOn_Icc_of_le hT).mpr hd).abs

open MeasureTheory Filter in
/-- Convergence of the initial values and L¹ convergence of the surpluses imply
    uniform convergence of the trajectories on the whole closed time interval. -/
theorem tendstoUniformlyOn_of_initial_and_surplus_tendsto {t₀ T : ℝ} (hT : t₀ ≤ T)
    {sₙ : ℕ → ℝ → Dynamics} {s : ℝ → Dynamics} {Aₙ : ℕ → ℝ → ℝ} {A : ℝ → ℝ}
    (solutions : ∀ n, IsTrajectoryOn (Set.Icc t₀ T) (sₙ n) (Aₙ n))
    (solution : IsTrajectoryOn (Set.Icc t₀ T) s A)
    (initial : Tendsto (fun n => Aₙ n t₀) atTop (nhds (A t₀)))
    (surplus : Tendsto (fun n => lpNorm
      (fun u => (sₙ n u).correctionSurplus - (s u).correctionSurplus) 1
      (volume.restrict (Set.Icc t₀ T))) atTop (nhds 0)) :
    TendstoUniformlyOn Aₙ A atTop (Set.Icc t₀ T) := by
  have initialError : Tendsto (fun n => |Aₙ n t₀ - A t₀|) atTop (nhds 0) := by
    simpa only [sub_self, abs_zero] using (initial.sub (tendsto_const_nhds (x := A t₀))).abs
  have totalError := initialError.add surplus
  rw [add_zero] at totalError
  apply Metric.tendstoUniformlyOn_iff.mpr
  intro ε hε
  filter_upwards [totalError.eventually_lt_const hε] with n hn
  intro t ht
  have seg : Set.uIcc t₀ T ⊆ Set.Icc t₀ T := by rw [Set.uIcc_of_le hT]
  have bounded := isCompact_uIcc.bddAbove_image
    ((((solutions n).ac t₀ T seg).uniformContinuousOn.continuousOn.sub
      (solution.ac t₀ T seg).uniformContinuousOn.continuousOn).abs)
  rw [Set.uIcc_of_le hT] at bounded
  rw [dist_comm, Real.dist_eq]
  exact lt_of_le_of_lt (le_csSup bounded ⟨t, ht, rfl⟩)
    ((uniform_trajectory_stability hT (solutions n) solution).trans_lt hn)

end Dynamics
end AANA
