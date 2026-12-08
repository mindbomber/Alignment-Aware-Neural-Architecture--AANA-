import AanaFeedbackLongHorizon
import Mathlib.Analysis.Calculus.ContDiff.RCLike

open MeasureTheory
open scoped NNReal

namespace AANA.Dynamics.Feedback

noncomputable section

variable (c : Feedback) {t₀ T : ℝ}

private theorem le_of_ae_deriv_add_mul_le {F g : ℝ → ℝ} {k C : ℝ} (hT : t₀ ≤ T)
    (hF : AbsolutelyContinuousOnInterval F t₀ T)
    (hderiv : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), HasDerivAt F (g u) u)
    (hineq : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), g u + k * F u ≤ k * C)
    (hinit : F t₀ ≤ C) {t : ℝ} (ht : t ∈ Set.Icc t₀ T) : F t ≤ C := by
  let W := fun u : ℝ => Real.exp (k * (u - t₀))
  let P := fun u : ℝ => W u * (F u - C)
  have hWdiff : ContDiff ℝ 1 W := by unfold W; fun_prop
  obtain ⟨_, hWlip⟩ := hWdiff.contDiffOn.exists_lipschitzOnWith one_ne_zero
    (convex_uIcc (𝕜 := ℝ) t₀ T) isCompact_uIcc
  have hconst : AbsolutelyContinuousOnInterval (fun _ : ℝ => C) t₀ T :=
    (LipschitzWith.const C).lipschitzOnWith.absolutelyContinuousOnInterval
  have hP : AbsolutelyContinuousOnInterval P t₀ T :=
    hWlip.absolutelyContinuousOnInterval.mul (hF.sub hconst)
  have hWderiv (u : ℝ) : HasDerivAt W (k * W u) u := by
    simpa only [W, id_eq, mul_one, mul_comm] using
      (((hasDerivAt_id u).sub_const t₀).const_mul k).exp
  have hnonpos : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), deriv P u ≤ 0 := by
    filter_upwards [hderiv, hineq] with u hu hi
    calc
      deriv P u = k * W u * (F u - C) + W u * g u := ((hWderiv u).mul (hu.sub_const C)).deriv
      _ = W u * (g u + k * F u - k * C) := by ring
      _ ≤ 0 := mul_nonpos_of_nonneg_of_nonpos (Real.exp_pos _).le (sub_nonpos.mpr hi)
  have seg : Set.Icc t₀ t ⊆ Set.Icc t₀ T := Set.Icc_subset_Icc le_rfl ht.2
  have hsub : AbsolutelyContinuousOnInterval P t₀ t := hP.mono (by
    simpa only [Set.uIcc_of_le ht.1, Set.uIcc_of_le hT] using seg)
  have hmono := intervalIntegral.integral_mono_ae_restrict ht.1 hsub.intervalIntegrable_deriv
    (intervalIntegrable_const (c := (0 : ℝ))) (ae_restrict_of_ae_restrict_of_subset seg hnonpos)
  rw [hsub.integral_deriv_eq_sub, intervalIntegral.integral_zero] at hmono
  have hP₀ : P t₀ ≤ 0 := by simpa [P, W, sub_nonpos] using hinit
  have hPt : P t ≤ 0 := (sub_nonpos.mp hmono).trans hP₀
  exact sub_nonpos.mp (nonpos_of_mul_nonpos_right hPt (Real.exp_pos (k * (t - t₀))))

theorem abs_primitive_sub_le {g : ℝ → ℝ} {initial B : ℝ}
    (hg : IntegrableOn g (Set.Icc t₀ T))
    (hB : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), |g u| ≤ B)
    {s t : ℝ} (hs : t₀ ≤ s) (hst : s ≤ t) (ht : t ≤ T) :
    |(initial + (∫ u in t₀..t, g u)) - (initial + ∫ u in t₀..s, g u)| ≤ B * (t - s) := by
  have hleft : IntervalIntegrable g volume t₀ s := (intervalIntegrable_iff_integrableOn_Icc_of_le hs).mpr
    (hg.mono_set (Set.Icc_subset_Icc le_rfl (hst.trans ht)))
  have hright : IntervalIntegrable g volume s t := (intervalIntegrable_iff_integrableOn_Icc_of_le hst).mpr
    (hg.mono_set (Set.Icc_subset_Icc hs ht))
  rw [← intervalIntegral.integral_add_adjacent_intervals hleft hright]
  have heq : (initial + ((∫ u in t₀..s, g u) + ∫ u in s..t, g u)) -
      (initial + ∫ u in t₀..s, g u) = ∫ u in s..t, g u := by ring
  rw [heq]
  have hmono := intervalIntegral.integral_mono_ae_restrict hst hright.abs (intervalIntegrable_const (c := B))
    (ae_restrict_of_ae_restrict_of_subset (Set.Icc_subset_Icc hs ht) hB)
  rw [intervalIntegral.integral_const, smul_eq_mul, mul_comm (t - s)] at hmono
  exact (intervalIntegral.abs_integral_le_integral_abs hst).trans hmono

/-- If gain times maximum delay is strictly below one, the tracking error is bounded
    uniformly in the horizon. The residual bound is for the signed combination of delay and noise. -/
theorem uniform_tracking_bound_of_small_delay (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) {D : ℝ≥0} {ρ : ℝ}
    (hdelay : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T), schedule.delayAt t ≤ D)
    (hresidual : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T),
      |c.referenceErrorWithSchedule hT noise t schedule| ≤ ρ)
    (hsmall : (c.gain : ℝ) * D < 1) :
    dist (c.referencePath t₀ T) (c.globalTrajectoryWithSchedule hT initial hn schedule) ≤
      max |initial - c.referenceInitial| (((1 + (c.gain : ℝ) * D) * ρ) / (1 - (c.gain : ℝ) * D)) := by
  let k : ℝ := c.gain
  let q : ℝ := k * D
  let A := c.globalTrajectoryWithSchedule hT initial hn schedule
  let E := A - c.referencePath t₀ T
  let M := ‖E‖
  let e₀ := initial - c.referenceInitial
  let r := fun u : ℝ => c.referenceErrorWithSchedule hT noise u schedule
  let S := fun u : ℝ => c.surplusWithSchedule hT noise A u schedule
  let g := fun u : ℝ => k * (r u - E (schedule.sampleTime hT u))
  let F := fun u : ℝ => e₀ + ∫ w in t₀..u, g w
  let C := max |e₀| (ρ + q * (M + ρ))
  have hk : 0 ≤ k := c.gain.coe_nonneg
  have hM : 0 ≤ M := norm_nonneg _
  have hg_eq : g = fun u => S u - c.referenceRate := by
    funext u
    let s := schedule.sampleTime hT u
    change k * (c.reference t₀ u - c.reference t₀ s - noise u - (A s - c.reference t₀ s)) =
      c.referenceRate + k * (c.reference t₀ u - (A s + noise u)) - c.referenceRate
    ring
  have hSint : IntegrableOn S (Set.Icc t₀ T) := c.integrable_surplusWithSchedule hT hn A schedule
  have hg : IntegrableOn g (Set.Icc t₀ T) := by
    rw [hg_eq]
    exact hSint.sub (continuous_const.continuousOn.integrableOn_compact isCompact_Icc)
  have hF_eq (t : Set.Icc t₀ T) : E t = F t := by
    have hSi : IntervalIntegrable S volume t₀ t := (intervalIntegrable_iff_integrableOn_Icc_of_le t.property.1).mpr
      (hSint.mono_set (Set.Icc_subset_Icc le_rfl t.property.2))
    change A t - (c.referenceInitial + ((t : ℝ) - t₀) * c.referenceRate) = e₀ + ∫ u in t₀..(t : ℝ), g u
    rw [hg_eq, intervalIntegral.integral_sub hSi intervalIntegrable_const,
      intervalIntegral.integral_const, smul_eq_mul]
    have ha : A t = initial + ∫ u in t₀..(t : ℝ), S u :=
      c.globalTrajectoryWithSchedule_integral hT initial hn schedule t
    rw [ha]
    dsimp only [e₀]
    ring
  have hint := (intervalIntegrable_iff_integrableOn_Icc_of_le hT).mpr hg
  have hconst : AbsolutelyContinuousOnInterval (fun _ : ℝ => e₀) t₀ T :=
    (LipschitzWith.const e₀).lipschitzOnWith.absolutelyContinuousOnInterval
  have hAC : AbsolutelyContinuousOnInterval F t₀ T :=
    hconst.add (hint.absolutelyContinuousOnInterval_intervalIntegral Set.left_mem_uIcc)
  have hderiv : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), HasDerivAt F (g u) u := by
    apply (ae_restrict_iff' measurableSet_Icc).mpr
    filter_upwards [hint.ae_hasDerivAt_integral] with u hu hut
    exact (hu (Set.Icc_subset_uIcc hut) t₀ Set.left_mem_uIcc).const_add e₀
  have hg_bound : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), |g u| ≤ k * (M + ρ) := by
    filter_upwards [hresidual] with u hu
    change |k * (r u - E (schedule.sampleTime hT u))| ≤ _
    rw [abs_mul, abs_of_nonneg hk, add_comm M]
    exact mul_le_mul_of_nonneg_left ((abs_sub _ _).trans
      (add_le_add hu (by simpa only [Real.norm_eq_abs] using E.norm_coe_le_norm (schedule.sampleTime hT u)))) hk
  have hdamped : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), |g u + k * F u| ≤ k * C := by
    filter_upwards [hresidual, hdelay, ae_restrict_mem measurableSet_Icc] with u hu hd hut
    let s := schedule.sampleTime hT u
    have hs : (s : ℝ) ≤ u := schedule.sampleTime_le hT hut
    have hlag : u - (s : ℝ) ≤ D := by
      change u - (schedule.sampleTime hT u : ℝ) ≤ (D : ℝ)
      rw [sample_lag_eq_min hT hut schedule]
      exact (min_le_right _ _).trans hd
    have hgap : |F u - F s| ≤ k * (M + ρ) * (u - (s : ℝ)) :=
      abs_primitive_sub_le hg hg_bound s.property.1 hs hut.2
    have heq : g u + k * F u = k * (r u + (F u - F s)) := by
      change k * (r u - E s) + k * F u = _
      rw [hF_eq s]
      ring
    have hρ : 0 ≤ ρ := (abs_nonneg _).trans hu
    rw [heq, abs_mul, abs_of_nonneg hk]
    apply mul_le_mul_of_nonneg_left _ hk
    calc
      _ ≤ ρ + k * (M + ρ) * (u - (s : ℝ)) := (abs_add_le _ _).trans (add_le_add hu hgap)
      _ ≤ ρ + k * (M + ρ) * D := add_le_add le_rfl
        (mul_le_mul_of_nonneg_left hlag (mul_nonneg hk (add_nonneg hM hρ)))
      _ = ρ + q * (M + ρ) := by dsimp only [q]; ring
      _ ≤ C := le_max_right _ _
  have hinitAbs : |F t₀| ≤ C := by
    simpa only [F, intervalIntegral.integral_same, add_zero] using (le_max_left |e₀| (ρ + q * (M + ρ)))
  have hupper : ∀ t ∈ Set.Icc t₀ T, F t ≤ C := fun _ =>
    le_of_ae_deriv_add_mul_le hT hAC hderiv
    (hdamped.mono fun u hu => (le_abs_self (g u + k * F u)).trans hu)
    ((le_abs_self _).trans hinitAbs)
  have hlower : ∀ t ∈ Set.Icc t₀ T, -F t ≤ C := fun _ =>
    le_of_ae_deriv_add_mul_le (F := -F) (g := -g) hT hAC.neg
    (hderiv.mono fun _ hu => hu.neg)
    (hdamped.mono fun u hu => by
      change -g u + k * -F u ≤ k * C
      have h := (neg_le_abs (g u + k * F u)).trans hu
      linarith)
    ((neg_le_abs (F t₀)).trans hinitAbs)
  have hMC : M ≤ C := (ContinuousMap.norm_le _ ((abs_nonneg _).trans (le_max_left _ _))).mpr fun t => by
    rw [Real.norm_eq_abs, hF_eq t, abs_le]
    exact ⟨by linarith [hlower t t.property], hupper t t.property⟩
  change dist (c.referencePath t₀ T) A ≤ max |e₀| (((1 + q) * ρ) / (1 - q))
  rw [dist_comm, dist_eq_norm]
  change M ≤ _
  by_contra! hlarge
  have hinit := (le_max_left _ _).trans_lt hlarge
  have hq : q < 1 := hsmall
  have hforcing := (div_lt_iff₀ (sub_pos.mpr hq)).mp ((le_max_right _ _).trans_lt hlarge)
  exact (not_lt_of_ge hMC) (max_lt hinit (by linarith))

/-- A reference margin greater than the horizon-independent tracking error bound
    keeps the closed-loop trajectory at or above its target. -/
theorem target_le_globalTrajectory_of_small_delay (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) {D : ℝ≥0} {ρ margin target : ℝ}
    (hdelay : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T), schedule.delayAt t ≤ D)
    (hresidual : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T),
      |c.referenceErrorWithSchedule hT noise t schedule| ≤ ρ)
    (hsmall : (c.gain : ℝ) * D < 1)
    (href : ∀ t : Set.Icc t₀ T, target + margin ≤ c.referencePath t₀ T t)
    (hbudget : max |initial - c.referenceInitial|
      (((1 + (c.gain : ℝ) * D) * ρ) / (1 - (c.gain : ℝ) * D)) ≤ margin)
    (t : Set.Icc t₀ T) : target ≤ c.globalTrajectoryWithSchedule hT initial hn schedule t := by
  have hdist := (c.uniform_tracking_bound_of_small_delay hT initial hn schedule hdelay hresidual hsmall).trans hbudget
  have ht := (ContinuousMap.dist_le (dist_nonneg.trans hdist)).mp hdist t
  rw [Real.dist_eq] at ht
  linarith [le_abs_self (c.referencePath t₀ T t - c.globalTrajectoryWithSchedule hT initial hn schedule t), href t]

end
end AANA.Dynamics.Feedback
