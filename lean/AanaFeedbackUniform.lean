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

/-- Forgetting of an initial difference with shared forcing and a causal, bounded observation
delay. The homogeneous difference may be any absolutely continuous real-line representative. -/
theorem delayed_difference_decay {a b k D μ : ℝ} (hab : a ≤ b)
    (hk : 0 ≤ k) (hμ : 0 < μ) (hμk : μ < k)
    (hsmall : k ^ 2 * D * Real.exp (2 * μ * D) < k - μ)
    {F σ : ℝ → ℝ} (hF : AbsolutelyContinuousOnInterval F a b)
    (hs : ∀ t ∈ Set.Icc a b, σ t ∈ Set.Icc a t)
    (hlag : ∀ᵐ t ∂volume.restrict (Set.Icc a b), t - σ t ≤ D)
    (hd : ∀ᵐ t ∂volume.restrict (Set.Icc a b), HasDerivAt F (-k * F (σ t)) t)
    {t : ℝ} (ht : t ∈ Set.Icc a b) :
    |F t| ≤ Real.exp (-(μ * (t - a))) * |F a| := by
  let W := fun u : ℝ => Real.exp (μ * (u - a))
  let Y := fun u => W u * F u
  have hWdiff : ContDiff ℝ 1 W := by unfold W; fun_prop
  obtain ⟨_, hLip⟩ := hWdiff.contDiffOn.exists_lipschitzOnWith one_ne_zero
    (convex_uIcc (𝕜 := ℝ) a b) isCompact_uIcc
  have hY : AbsolutelyContinuousOnInterval Y a b := hLip.absolutelyContinuousOnInterval.mul hF
  have hcont : ContinuousOn (fun u => |Y u|) (Set.Icc a b) := by
    simpa [Set.uIcc_of_le hab] using hY.continuousOn.abs
  obtain ⟨v, hv, hvmax⟩ := isCompact_Icc.exists_isMaxOn (Set.nonempty_Icc.mpr hab) hcont
  let M := |Y v|
  have hM : 0 ≤ M := abs_nonneg _
  have hbound {u : ℝ} (hu : u ∈ Set.Icc a b) : |F u| ≤ Real.exp (-(μ*(u-a))) * M := by
    have h : W u * |F u| ≤ M := by
      simpa [M, Y, abs_mul, abs_of_pos (Real.exp_pos _), W] using hvmax hu
    rw [Real.exp_neg, ← div_eq_inv_mul]
    exact (le_div_iff₀ (Real.exp_pos _)).mpr (by simpa [W, mul_comm] using h)
  let K := k^2 * D * Real.exp (2*μ*D)
  let C := max |F a| (K*M/(k-μ))
  let G := fun u => μ * W u * F u + W u * (-k * F (σ u))
  have hdY : ∀ᵐ u ∂volume.restrict (Set.Icc a b), HasDerivAt Y (G u) u := by
    filter_upwards [hd] with u hu
    have hw : HasDerivAt W (μ * W u) u := by
      simpa only [W, id_eq, mul_one, mul_comm] using
        (((hasDerivAt_id u).sub_const a).const_mul μ).exp
    simpa [Y, G, mul_comm, mul_assoc, mul_left_comm] using hw.mul hu
  have hforce : ∀ᵐ u ∂volume.restrict (Set.Icc a b), |G u + (k-μ) * Y u| ≤ (k-μ)*C := by
    filter_upwards [hlag, ae_restrict_mem measurableSet_Icc] with u hdu hu
    have hsu := hs u hu
    have hsub : Set.Icc (σ u) u ⊆ Set.Icc a b := Set.Icc_subset_Icc hsu.1 hu.2
    let B := k * Real.exp (-(μ*(u-2*D-a))) * M
    have hB : 0 ≤ B := by dsimp [B]; positivity
    have hderBound : ∀ᵐ x ∂volume.restrict (Set.Icc (σ u) u), |deriv F x| ≤ B := by
      filter_upwards [ae_restrict_of_ae_restrict_of_subset hsub hd,
        ae_restrict_of_ae_restrict_of_subset hsub hlag, ae_restrict_mem measurableSet_Icc] with x hdx hlagx hx
      have hsx := hs x (hsub hx)
      have hσx : σ x ∈ Set.Icc a b := ⟨hsx.1, hsx.2.trans (hsub hx).2⟩
      have htime : u-2*D ≤ σ x := by linarith [hx.1]
      have hexp : Real.exp (-(μ*(σ x-a))) ≤ Real.exp (-(μ*(u-2*D-a))) :=
        Real.exp_le_exp.mpr (by nlinarith [mul_le_mul_of_nonneg_left htime hμ.le])
      rw [hdx.deriv, abs_mul, abs_neg, abs_of_nonneg hk]
      exact (mul_le_mul_of_nonneg_left ((hbound hσx).trans (mul_le_mul_of_nonneg_right hexp hM)) hk).trans_eq
        (by dsimp [B]; ring)
    have hseg : AbsolutelyContinuousOnInterval F (σ u) u := hF.mono
      (by simpa only [Set.uIcc_of_le hsu.2, Set.uIcc_of_le hab] using hsub)
    have hgap : |F u - F (σ u)| ≤ B * D := calc
      _ = |∫ x in σ u..u, deriv F x| := by rw [hseg.integral_deriv_eq_sub]
      _ ≤ ∫ x in σ u..u, |deriv F x| := intervalIntegral.abs_integral_le_integral_abs hsu.2
      _ ≤ ∫ _x in σ u..u, B := intervalIntegral.integral_mono_ae_restrict hsu.2
        hseg.intervalIntegrable_deriv.abs intervalIntegrable_const hderBound
      _ ≤ B * D := by rw [intervalIntegral.integral_const, smul_eq_mul, mul_comm]; exact mul_le_mul_of_nonneg_left hdu hB
    have hw : 0 ≤ k * W u := mul_nonneg hk (Real.exp_pos _).le
    calc
      |G u + (k-μ)*Y u| = |(k * W u) * (F u - F (σ u))| := by congr 1; dsimp [G,Y]; ring
      _ ≤ k * W u * (B * D) := by rw [abs_mul, abs_of_nonneg hw]; exact mul_le_mul_of_nonneg_left hgap hw
      _ = K*M := by
        have he : W u * Real.exp (-(μ*(u-2*D-a))) = Real.exp (2*μ*D) := by
          dsimp only [W]; rw [← Real.exp_add]; congr 1; ring
        dsimp only [B,K]
        linear_combination (k^2 * D * M) * he
      _ ≤ (k-μ)*C := by
        have h := (div_le_iff₀ (sub_pos.mpr hμk)).mp (le_max_right |F a| (K*M/(k-μ)))
        simpa [C, mul_comm] using h
  have hinit : |Y a| ≤ C := by simp [Y, W, C]
  have upper := le_of_ae_deriv_add_mul_le hab hY hdY
    (hforce.mono fun u hu => (le_abs_self _).trans hu) ((le_abs_self _).trans hinit) hv
  have lower := le_of_ae_deriv_add_mul_le (F := -Y) (g := -G) hab hY.neg
    (hdY.mono fun u hu => hu.neg) (hforce.mono fun u hu => by
      change -G u + (k-μ)*(-Y u) ≤ (k-μ)*C
      linarith [(neg_le_abs (G u+(k-μ)*Y u)).trans hu])
    ((neg_le_abs _).trans hinit) hv
  have hMC : M ≤ C := abs_le.mpr ⟨by change -Y v ≤ C at lower; linarith, upper⟩
  have hfinal : M ≤ |F a| := by
    by_contra! h
    have hlt : K*M/(k-μ) < M := (div_lt_iff₀ (sub_pos.mpr hμk)).mpr
      (by simpa [K, mul_comm] using mul_lt_mul_of_pos_right hsmall (lt_of_le_of_lt (abs_nonneg _) h))
    exact (not_lt_of_ge hMC) (max_lt h hlt)
  exact (hbound ht).trans (mul_le_mul_of_nonneg_left hfinal (Real.exp_pos _).le)

/-- Input-to-state estimate for the difference of two delayed trajectories with common
    gain, reference and schedule. Here n is their signed observation-noise difference. -/
theorem delayed_difference_with_noise {a b μ ρ : ℝ} (hab : a ≤ b) (k D : ℝ≥0)
    (schedule : DelaySchedule) (hμ : 0 < μ) (hμk : μ < k)
    (hsmall : (k : ℝ)^2 * D * Real.exp (2 * μ * D) < k - μ)
    (hgain : (k : ℝ) * D < 1) (hρ : 0 ≤ ρ)
    (hlag : ∀ᵐ u ∂volume.restrict (Set.Icc a b), schedule.delayAt u ≤ D)
    {n F : ℝ → ℝ} (hn : IntegrableOn n (Set.Icc a b))
    (hnoise : ∀ᵐ u ∂volume.restrict (Set.Icc a b), |n u| ≤ ρ)
    (hF : AbsolutelyContinuousOnInterval F a b)
    (hd : ∀ᵐ u ∂volume.restrict (Set.Icc a b),
      HasDerivAt F (-(k : ℝ) * (F (schedule.sampleTime hab u) + n u)) u)
    {t : ℝ} (ht : t ∈ Set.Icc a b) :
    |F t| ≤ Real.exp (-(μ * (t - a))) * |F a| + ((1 + (k : ℝ)*D)*ρ)/(1-(k : ℝ)*D) := by
  let zeroRef : Feedback := ⟨0, 0, k, 0⟩
  let A := zeroRef.globalTrajectoryWithSchedule hab 0 hn schedule
  let S := fun u => zeroRef.surplusWithSchedule hab n A u schedule
  let P := fun u => ∫ x in a..u, S x
  have hint := (intervalIntegrable_iff_integrableOn_Icc_of_le hab).mpr
    (zeroRef.integrable_surplusWithSchedule hab hn A schedule)
  have hP : AbsolutelyContinuousOnInterval P a b :=
    hint.absolutelyContinuousOnInterval_intervalIntegral Set.left_mem_uIcc
  have hPA (x : Set.Icc a b) : P x = A x := by
    simpa [P, S, A] using (zeroRef.globalTrajectoryWithSchedule_integral hab 0 hn schedule x).symm
  have hdP : ∀ᵐ u ∂volume.restrict (Set.Icc a b), HasDerivAt P (S u) u := by
    apply (ae_restrict_iff' measurableSet_Icc).mpr
    filter_upwards [hint.ae_hasDerivAt_integral] with u hu hut
    exact hu (Set.Icc_subset_uIcc hut) a Set.left_mem_uIcc
  have hdFP : ∀ᵐ u ∂volume.restrict (Set.Icc a b),
      HasDerivAt (F - P) (-(k : ℝ) * ((F - P) (schedule.sampleTime hab u))) u := by
    filter_upwards [hd, hdP] with u hf hp
    convert hf.sub hp using 1
    simp only [Pi.sub_apply, hPA, S, surplusWithSchedule, reference, zeroRef]
    ring
  have hs (u : ℝ) (hu : u ∈ Set.Icc a b) :
      (schedule.sampleTime hab u : ℝ) ∈ Set.Icc a u :=
    ⟨(schedule.sampleTime hab u).property.1, schedule.sampleTime_le hab hu⟩
  have htime : ∀ᵐ u ∂volume.restrict (Set.Icc a b), u - (schedule.sampleTime hab u : ℝ) ≤ D := by
    filter_upwards [hlag, ae_restrict_mem measurableSet_Icc] with u hdu hu
    rw [sample_lag_eq_min hab hu schedule]
    exact (min_le_right _ _).trans hdu
  have hdec := delayed_difference_decay hab k.coe_nonneg hμ hμk hsmall
    (hF.sub hP) hs htime hdFP ht
  have hres : ∀ᵐ u ∂volume.restrict (Set.Icc a b),
      |zeroRef.referenceErrorWithSchedule hab n u schedule| ≤ ρ := by
    simpa [referenceErrorWithSchedule, reference, zeroRef] using hnoise
  have hdist := zeroRef.uniform_tracking_bound_of_small_delay hab 0 hn schedule hlag hres hgain
  have hpnt := (ContinuousMap.dist_le (dist_nonneg.trans hdist)).mp hdist ⟨t, ht⟩
  have hpos : 0 ≤ ((1 + (k : ℝ)*D)*ρ)/(1-(k : ℝ)*D) := by
    exact div_nonneg (mul_nonneg (by positivity) hρ) (sub_nonneg.mpr hgain.le)
  have hpart : |P t| ≤ ((1 + (k : ℝ)*D)*ρ)/(1-(k : ℝ)*D) := by
    rw [show P t = A ⟨t, ht⟩ from hPA ⟨t, ht⟩]
    simpa [Real.dist_eq, referencePath, reference, zeroRef, A, max_eq_right hpos] using hpnt
  have hinit : P a = 0 := by simp [P]
  simp only [Pi.sub_apply, hinit, sub_zero] at hdec
  calc
    |F t| = |(F t - P t) + P t| := by rw [sub_add_cancel]
    _ ≤ _ := (abs_add_le _ _).trans (add_le_add hdec hpart)

/-- The conditional affine mean has fixed point α/β when the clearance rate is nonzero. -/
theorem edit_mean_fixed {α β : ℝ} (hβ : β ≠ 0) :
    (1-β)*(α/β) + α = α/β := by field_simp; ring

/-- Exact forgetting along repeated applications of the conditional mean. -/
theorem edit_mean_difference {α β : ℝ} {x y : ℕ → ℝ}
    (hx : ∀ j, x (j+1) = (1-β)*x j + α) (hy : ∀ j, y (j+1) = (1-β)*y j + α)
    (j : ℕ) : x j - y j = (1-β)^j * (x 0-y 0) := by
  induction j with
  | zero => simp
  | succ j ih =>
    rw [hx, hy, pow_succ]
    linear_combination (1-β) * ih

end
end AANA.Dynamics.Feedback
