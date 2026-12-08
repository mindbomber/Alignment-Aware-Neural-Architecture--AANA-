import AanaFeedbackUniform
import Mathlib.Analysis.Calculus.Deriv.Pow

open MeasureTheory
open scoped NNReal

namespace AANA.Dynamics.Feedback

noncomputable section

/-- Yorke's excursion factor for gain times maximum delay. -/
def excursionFactor (q : ℝ) : ℝ :=
  if q ≤ 1 then q ^ 2 / 2 else q - 1 / 2

private theorem excursionFactor_nonneg (q : ℝ) : 0 ≤ excursionFactor q := by
  unfold excursionFactor
  split
  · positivity
  · linarith

theorem excursionFactor_lt_one {q : ℝ} (hq₀ : 0 ≤ q) (hq : q < 3 / 2) : excursionFactor q < 1 := by
  unfold excursionFactor
  split
  · nlinarith [mul_nonneg hq₀ (sub_nonneg.mpr ‹q ≤ 1›)]
  · linarith

private def excursionRate (k D a u : ℝ) : ℝ :=
  k * max 0 (min 1 (k * (a + D - u)))

private theorem excursionRate_continuous (k D a : ℝ) : Continuous (excursionRate k D a) := by
  unfold excursionRate
  fun_prop

private theorem excursionRate_nonneg {k : ℝ} (hk : 0 ≤ k) (D a u : ℝ) :
    0 ≤ excursionRate k D a u :=
  mul_nonneg hk (le_max_left _ _)

private theorem ramp_integral (k b x y : ℝ) :
    (∫ u in x..y, k * (k * (b - u))) =
      (k * (b - x)) ^ 2 / 2 - (k * (b - y)) ^ 2 / 2 := by
  have hderiv (u : ℝ) :
      HasDerivAt (fun v => -((k * (b - v)) ^ 2) / 2) (k * (k * (b - u))) u := by
    convert ((((hasDerivAt_const u b).sub (hasDerivAt_id u)).const_mul k).pow 2).neg.div_const 2 using 1
    simp only [Pi.sub_apply, id_eq, zero_sub]
    ring
  have hcont : Continuous (fun u : ℝ => k * (k * (b - u))) := by fun_prop
  rw [intervalIntegral.integral_eq_sub_of_hasDerivAt (fun u _ => hderiv u) (hcont.intervalIntegrable _ _)]
  ring

private theorem integral_excursionRate {k D : ℝ} (hk : 0 ≤ k) (hD : 0 ≤ D) (a : ℝ) :
    (∫ u in a..(a + D), excursionRate k D a u) = excursionFactor (k * D) := by
  have ha : a ≤ a + D := le_add_of_nonneg_right hD
  by_cases hq : k * D ≤ 1
  · have heq : (∫ u in a..(a + D), excursionRate k D a u) =
        ∫ u in a..(a + D), k * (k * (a + D - u)) := by
      apply intervalIntegral.integral_congr
      intro u hu
      rw [Set.uIcc_of_le ha] at hu
      have hlo := mul_nonneg hk (sub_nonneg.mpr hu.2)
      have hhi := (mul_le_mul_of_nonneg_left (show a + D - u ≤ D by linarith [hu.1]) hk).trans hq
      rw [excursionRate, min_eq_right hhi, max_eq_right hlo]
    rw [heq, ramp_integral, excursionFactor, if_pos hq]
    ring
  · have hkpos : 0 < k := by
      by_contra! hn
      have hz := le_antisymm hn hk
      simp [hz] at hq
    let b := a + D - 1 / k
    have hb₀ : a ≤ b := by
      have h := (div_le_iff₀ hkpos).mpr (show 1 ≤ D * k by linarith [mul_comm D k])
      dsimp [b]
      linarith
    have hb₁ : b ≤ a + D := sub_le_self _ (div_nonneg zero_le_one hk)
    have hbval : k * (a + D - b) = 1 := by
      rw [show a + D - b = 1 / k by dsimp [b]; ring]
      field_simp
    have hint := excursionRate_continuous k D a
    have hleft : (∫ u in a..b, excursionRate k D a u) = (b - a) * k := by
      rw [← smul_eq_mul, ← intervalIntegral.integral_const]
      apply intervalIntegral.integral_congr
      intro u hu
      rw [Set.uIcc_of_le hb₀] at hu
      have h := mul_le_mul_of_nonneg_left (sub_le_sub_left hu.2 (a + D)) hk
      rw [hbval] at h
      rw [excursionRate, min_eq_left h, max_eq_right zero_le_one, mul_one]
    have hright : (∫ u in b..(a + D), excursionRate k D a u) = 1 / 2 := by
      calc
        _ = ∫ u in b..(a + D), k * (k * (a + D - u)) := by
          apply intervalIntegral.integral_congr
          intro u hu
          rw [Set.uIcc_of_le hb₁] at hu
          have h := mul_le_mul_of_nonneg_left (sub_le_sub_left hu.1 (a + D)) hk
          rw [hbval] at h
          rw [excursionRate, min_eq_right h, max_eq_right (mul_nonneg hk (sub_nonneg.mpr hu.2))]
        _ = _ := by rw [ramp_integral, hbval]; ring
    rw [← intervalIntegral.integral_add_adjacent_intervals (hint.intervalIntegrable a b)
      (hint.intervalIntegrable b (a + D)), hleft, hright, excursionFactor, if_neg hq]
    linarith [hbval]

private theorem integral_excursionRate_le {k D a t : ℝ} (hk : 0 ≤ k) (hD : 0 ≤ D) (hat : a ≤ t) :
    (∫ u in a..t, excursionRate k D a u) ≤ excursionFactor (k * D) := by
  have heq := integral_excursionRate hk hD a
  have hc := excursionRate_continuous k D a
  rcases le_total t (a + D) with h | h
  · rw [← heq]
    exact intervalIntegral.integral_mono_interval le_rfl hat h
      (Filter.Eventually.of_forall (excursionRate_nonneg hk D a)) (hc.intervalIntegrable _ _)
  · rw [← intervalIntegral.integral_add_adjacent_intervals (hc.intervalIntegrable a (a + D))
      (hc.intervalIntegrable (a + D) t), heq]
    have hz : (∫ u in (a + D)..t, excursionRate k D a u) = 0 := by
      rw [← intervalIntegral.integral_zero]
      apply intervalIntegral.integral_congr
      intro u hu
      rw [Set.uIcc_of_le h] at hu
      have hn := mul_nonpos_of_nonneg_of_nonpos hk (sub_nonpos.mpr hu.1)
      rw [excursionRate, max_eq_left ((min_le_right _ _).trans hn), mul_zero]
    simp only [hz, add_zero, le_refl]

variable {t₀ T : ℝ}

private theorem primitive_increment {g : ℝ → ℝ} {initial a b : ℝ} (hg : IntegrableOn g (Set.Icc t₀ T))
    (ha : t₀ ≤ a) (hab : a ≤ b) (hb : b ≤ T) :
    (initial + (∫ u in t₀..b, g u)) - (initial + ∫ u in t₀..a, g u) = ∫ u in a..b, g u := by
  have hleft := (intervalIntegrable_iff_integrableOn_Icc_of_le ha).mpr
    (hg.mono_set (Set.Icc_subset_Icc le_rfl (hab.trans hb)))
  have hright := (intervalIntegrable_iff_integrableOn_Icc_of_le hab).mpr
    (hg.mono_set (Set.Icc_subset_Icc ha hb))
  rw [← intervalIntegral.integral_add_adjacent_intervals hleft hright]
  ring

private theorem upper_excursion {g F r sample : ℝ → ℝ} {initial k D ρ M : ℝ}
    (hT : t₀ ≤ T) (hk : 0 ≤ k) (hD : 0 ≤ D) (hρ : 0 ≤ ρ) (hM : 0 ≤ M)
    (hg : IntegrableOn g (Set.Icc t₀ T)) (hF : ∀ u, F u = initial + ∫ w in t₀..u, g w)
    (hsample : ∀ u ∈ Set.Icc t₀ T, sample u ∈ Set.Icc t₀ u)
    (hdelay : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), u - sample u ≤ D)
    (hres : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), |r u| ≤ ρ)
    (hEq : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), g u = k * (r u - F (sample u)))
    (hbounded : ∀ u ∈ Set.Icc t₀ T, |F u| ≤ M) {t : ℝ} (ht : t ∈ Set.Icc t₀ T) :
    F t ≤ max |initial| (ρ + excursionFactor (k * D) * (M + ρ)) := by
  let B := ρ + excursionFactor (k * D) * (M + ρ)
  have hMB : 0 ≤ M + ρ := add_nonneg hM hρ
  have hB : ρ ≤ B := le_add_of_nonneg_right (mul_nonneg (excursionFactor_nonneg _) hMB)
  by_cases hlow : F t ≤ ρ
  · exact hlow.trans (hB.trans (le_max_right _ _))
  have hcont : ContinuousOn F (Set.Icc t₀ T) := by
    have hi : IntegrableOn g (Set.uIcc t₀ T) := by rwa [Set.uIcc_of_le hT]
    exact (continuousOn_const.add ((intervalIntegral.continuousOn_primitive_interval hi).mono
      Set.Icc_subset_uIcc)).congr (fun u _ => hF u)
  have hg_bound : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), |g u| ≤ k * (M + ρ) := by
    filter_upwards [hEq, hres, ae_restrict_mem measurableSet_Icc] with u he hr hu
    have hs := hsample u hu
    rw [he, abs_mul, abs_of_nonneg hk, add_comm M]
    exact mul_le_mul_of_nonneg_left ((abs_sub _ _).trans
      (add_le_add hr (hbounded _ ⟨hs.1, hs.2.trans hu.2⟩))) hk
  have hc (u : ℝ) (hu : u ∈ Set.Icc t₀ t) (hle : F u ≤ ρ) :
      ∃ w ∈ Set.Icc u t, F w = ρ :=
    intermediate_value_Icc hu.2 (hcont.mono (Set.Icc_subset_Icc hu.1 ht.2))
      ⟨hle, le_of_lt (lt_of_not_ge hlow)⟩
  let crossings := Set.Icc t₀ t ∩ F ⁻¹' {ρ}
  by_cases hcross : crossings.Nonempty
  · have hcompact : IsCompact crossings := isCompact_Icc.of_isClosed_subset
      ((hcont.mono (Set.Icc_subset_Icc le_rfl ht.2)).preimage_isClosed_of_isClosed
        isClosed_Icc isClosed_singleton) Set.inter_subset_left
    -- The last crossing of the noise band is the start of the excursion.
    obtain ⟨a, ⟨ha, haρ⟩, hlast⟩ := hcompact.exists_isMaxOn hcross continuous_id.continuousOn
    have haρ' : F a = ρ := haρ
    have habove (u : ℝ) (hu : u ∈ Set.Icc a t) : ρ ≤ F u := by
      by_contra! hu'
      obtain ⟨w, hw, hwρ⟩ := hc u ⟨ha.1.trans hu.1, hu.2⟩ hu'.le
      have hwa : w ≤ a := hlast ⟨⟨ha.1.trans (hu.1.trans hw.1), hw.2⟩, hwρ⟩
      have : u = w := by linarith [hu.1, hw.1]
      rw [this, hwρ] at hu'
      exact (lt_irrefl ρ) hu'
    have seg : Set.Icc a t ⊆ Set.Icc t₀ T := Set.Icc_subset_Icc ha.1 ht.2
    have hrate : ∀ᵐ u ∂volume.restrict (Set.Icc a t),
        g u ≤ (M + ρ) * excursionRate k D a u := by
      filter_upwards [ae_restrict_of_ae_restrict_of_subset seg hEq,
        ae_restrict_of_ae_restrict_of_subset seg hres, ae_restrict_of_ae_restrict_of_subset seg hdelay,
        ae_restrict_mem measurableSet_Icc] with u he hr hd hu
      have hs := hsample u (seg hu)
      by_cases hpast : a ≤ sample u
      · have h := habove (sample u) ⟨hpast, hs.2.trans hu.2⟩
        rw [he]
        exact (mul_nonpos_of_nonneg_of_nonpos hk (sub_nonpos.mpr ((le_abs_self _).trans (hr.trans h)))).trans
          (mul_nonneg hMB (excursionRate_nonneg hk D a u))
      · have hsa : sample u ≤ a := le_of_not_ge hpast
        have hgap := abs_primitive_sub_le hg hg_bound hs.1 hsa (ha.2.trans ht.2) (initial := initial)
        rw [← hF a, ← hF (sample u), haρ'] at hgap
        have hlevel : ρ - F (sample u) ≤ M + ρ := by
          linarith [(neg_le_abs (F (sample u))).trans (hbounded _ ⟨hs.1, hs.2.trans (seg hu).2⟩)]
        have hramp : ρ - F (sample u) ≤ (M + ρ) * (k * (a + D - u)) := by
          calc
            _ ≤ k * (M + ρ) * (a - sample u) := (le_abs_self _).trans hgap
            _ ≤ k * (M + ρ) * (a + D - u) :=
              mul_le_mul_of_nonneg_left (by linarith) (mul_nonneg hk hMB)
            _ = _ := by ring
        have hcap : ρ - F (sample u) ≤ (M + ρ) * min 1 (k * (a + D - u)) := by
          rcases le_total 1 (k * (a + D - u)) with h | h
          · simpa only [min_eq_left h, mul_one] using hlevel
          · simpa only [min_eq_right h] using hramp
        calc
          g u ≤ k * (ρ - F (sample u)) := by
            rw [he]
            exact mul_le_mul_of_nonneg_left (sub_le_sub_right ((le_abs_self _).trans hr) _) hk
          _ ≤ k * ((M + ρ) * max 0 (min 1 (k * (a + D - u)))) :=
            mul_le_mul_of_nonneg_left (hcap.trans (mul_le_mul_of_nonneg_left (le_max_right _ _) hMB)) hk
          _ = _ := by unfold excursionRate; ring
    have hgint := (intervalIntegrable_iff_integrableOn_Icc_of_le ha.2).mpr (hg.mono_set seg)
    have henv : Continuous (fun u => (M + ρ) * excursionRate k D a u) :=
      continuous_const.mul (excursionRate_continuous _ _ _)
    have hmono := intervalIntegral.integral_mono_ae_restrict ha.2 hgint (henv.intervalIntegrable _ _) hrate
    rw [intervalIntegral.integral_const_mul] at hmono
    have hincr : F t - F a = ∫ u in a..t, g u := by
      rw [hF t, hF a]
      exact primitive_increment hg ha.1 ha.2 ht.2
    have h := (hmono.trans (mul_le_mul_of_nonneg_left (integral_excursionRate_le hk hD ha.2) hMB))
    rw [← hincr, haρ'] at h
    apply le_trans _ (le_max_right |initial| B)
    dsimp only [B]
    linarith
  · have habove (u : ℝ) (hu : u ∈ Set.Icc t₀ t) : ρ ≤ F u := by
      by_contra! hu'
      obtain ⟨w, hw, hwρ⟩ := hc u hu hu'.le
      exact hcross ⟨w, ⟨hu.1.trans hw.1, hw.2⟩, hwρ⟩
    have seg : Set.Icc t₀ t ⊆ Set.Icc t₀ T := Set.Icc_subset_Icc le_rfl ht.2
    have hnonpos : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ t), g u ≤ 0 := by
      filter_upwards [ae_restrict_of_ae_restrict_of_subset seg hEq,
        ae_restrict_of_ae_restrict_of_subset seg hres, ae_restrict_mem measurableSet_Icc] with u he hr hu
      have hs := hsample u (seg hu)
      rw [he]
      exact mul_nonpos_of_nonneg_of_nonpos hk (sub_nonpos.mpr
        ((le_abs_self _).trans (hr.trans (habove _ ⟨hs.1, hs.2.trans hu.2⟩))))
    have h := intervalIntegral.integral_mono_ae_restrict ht.1
      ((intervalIntegrable_iff_integrableOn_Icc_of_le ht.1).mpr (hg.mono_set seg))
      (intervalIntegrable_const (c := (0 : ℝ))) hnonpos
    rw [intervalIntegral.integral_zero] at h
    rw [hF t]
    exact (add_le_of_nonpos_right h).trans ((le_abs_self initial).trans (le_max_left _ _))

variable (c : Feedback)

/-- The horizon-independent Yorke bound holds for measurable varying delays with gain times
    maximum delay strictly below (3/2), and for sign-changing bounded residuals. -/
theorem uniform_tracking_bound_of_yorke_delay (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) {D : ℝ≥0} {ρ : ℝ}
    (hρ : 0 ≤ ρ)
    (hdelay : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T), schedule.delayAt t ≤ D)
    (hres : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T), |c.referenceErrorWithSchedule hT noise t schedule| ≤ ρ)
    (hsmall : (c.gain : ℝ) * D < 3 / 2) :
    let α := excursionFactor ((c.gain : ℝ) * D)
    dist (c.referencePath t₀ T) (c.globalTrajectoryWithSchedule hT initial hn schedule) ≤
      max |initial - c.referenceInitial| ((1 + α) * ρ / (1 - α)) := by
  let k : ℝ := c.gain
  let A := c.globalTrajectoryWithSchedule hT initial hn schedule
  let E := A - c.referencePath t₀ T
  let M := ‖E‖
  let e₀ := initial - c.referenceInitial
  let α := excursionFactor (k * D)
  let C := max |e₀| (ρ + α * (M + ρ))
  let r := fun t => c.referenceErrorWithSchedule hT noise t schedule
  let sample := fun t => (schedule.sampleTime hT t : ℝ)
  let S := fun t => c.surplusWithSchedule hT noise A t schedule
  let g := fun t => S t - c.referenceRate
  let F := fun t : ℝ => e₀ + ∫ u in t₀..t, g u
  have hk : 0 ≤ k := c.gain.coe_nonneg
  have hD : 0 ≤ (D : ℝ) := D.coe_nonneg
  have hM : 0 ≤ M := norm_nonneg _
  have hSint : IntegrableOn S (Set.Icc t₀ T) := c.integrable_surplusWithSchedule hT hn A schedule
  have hg : IntegrableOn g (Set.Icc t₀ T) :=
    hSint.sub (continuous_const.continuousOn.integrableOn_compact isCompact_Icc)
  have hF_eq (t : Set.Icc t₀ T) : E t = F t := by
    have hSi : IntervalIntegrable S volume t₀ t := (intervalIntegrable_iff_integrableOn_Icc_of_le t.property.1).mpr
      (hSint.mono_set (Set.Icc_subset_Icc le_rfl t.property.2))
    change A t - (c.referenceInitial + ((t : ℝ) - t₀) * c.referenceRate) =
      e₀ + ∫ u in t₀..(t : ℝ), S u - c.referenceRate
    rw [intervalIntegral.integral_sub hSi intervalIntegrable_const, intervalIntegral.integral_const, smul_eq_mul]
    have ha : A t = initial + ∫ u in t₀..(t : ℝ), S u :=
      c.globalTrajectoryWithSchedule_integral hT initial hn schedule t
    rw [ha]
    dsimp only [e₀]
    ring
  have hs (u : ℝ) (hu : u ∈ Set.Icc t₀ T) : sample u ∈ Set.Icc t₀ u :=
    ⟨(schedule.sampleTime hT u).property.1, schedule.sampleTime_le hT hu⟩
  have hd : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), u - sample u ≤ (D : ℝ) := by
    filter_upwards [hdelay, ae_restrict_mem measurableSet_Icc] with u hu hut
    change u - (schedule.sampleTime hT u : ℝ) ≤ (D : ℝ)
    rw [sample_lag_eq_min hT hut schedule]
    exact (min_le_right _ _).trans hu
  have he : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), g u = k * (r u - F (sample u)) := by
    apply Filter.Eventually.of_forall
    intro u
    let s := schedule.sampleTime hT u
    change g u = k * (r u - F s)
    rw [← hF_eq s]
    change c.referenceRate + k * (c.reference t₀ u - (A s + noise u)) - c.referenceRate =
      k * (c.reference t₀ u - c.reference t₀ s - noise u - (A s - c.reference t₀ s))
    ring
  have hm (t : ℝ) (ht : t ∈ Set.Icc t₀ T) : |F t| ≤ M := by
    rw [← hF_eq ⟨t, ht⟩, ← Real.norm_eq_abs]
    exact E.norm_coe_le_norm ⟨t, ht⟩
  have hMC : M ≤ C := (ContinuousMap.norm_le _ ((abs_nonneg _).trans (le_max_left _ _))).mpr fun t => by
    rw [Real.norm_eq_abs, hF_eq t, abs_le]
    have hp : F t ≤ C := upper_excursion hT hk hD hρ hM hg (fun _ => rfl) hs hd hres he hm t.property
    have hneg (u : ℝ) : -F u = -e₀ + ∫ w in t₀..u, (-g) w := by
      simp only [F, Pi.neg_apply, intervalIntegral.integral_neg, neg_add]
    have hnEq : ∀ᵐ u ∂volume.restrict (Set.Icc t₀ T), (-g) u = k * ((-r) u - (-F) (sample u)) := by
      filter_upwards [he] with u hu
      simp only [Pi.neg_apply, hu]
      ring
    have hnegBound : -F t ≤ C := by
      have h := upper_excursion hT hk hD hρ hM hg.neg hneg hs hd
        (by simpa only [Pi.neg_apply, abs_neg] using hres) hnEq
        (fun u hu => by simpa only [Pi.neg_apply, abs_neg] using hm u hu) t.property
      simpa only [Pi.neg_apply, abs_neg] using h
    exact ⟨by linarith, hp⟩
  change dist (c.referencePath t₀ T) A ≤ max |e₀| ((1 + α) * ρ / (1 - α))
  rw [dist_comm, dist_eq_norm]
  change M ≤ _
  by_contra! hlarge
  have hi := (le_max_left _ _).trans_lt hlarge
  have hα : α < 1 := excursionFactor_lt_one (mul_nonneg hk hD) hsmall
  have hforce := (div_lt_iff₀ (sub_pos.mpr hα)).mp ((le_max_right _ _).trans_lt hlarge)
  exact (not_lt_of_ge hMC) (max_lt hi (by linarith))

/-- A reference margin that accommodates the Yorke bound preserves the alignment target. -/
theorem target_le_globalTrajectory_of_yorke_delay (hT : t₀ ≤ T) (initial : ℝ) {noise : ℝ → ℝ}
    (hn : IntegrableOn noise (Set.Icc t₀ T)) (schedule : DelaySchedule) {D : ℝ≥0} {ρ margin target : ℝ}
    (hρ : 0 ≤ ρ)
    (hdelay : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T), schedule.delayAt t ≤ D)
    (hres : ∀ᵐ t ∂volume.restrict (Set.Icc t₀ T), |c.referenceErrorWithSchedule hT noise t schedule| ≤ ρ)
    (hsmall : (c.gain : ℝ) * D < 3 / 2)
    (href : ∀ t : Set.Icc t₀ T, target + margin ≤ c.referencePath t₀ T t)
    (hbudget : max |initial - c.referenceInitial|
      ((1 + excursionFactor ((c.gain : ℝ) * D)) * ρ / (1 - excursionFactor ((c.gain : ℝ) * D))) ≤ margin)
    (t : Set.Icc t₀ T) : target ≤ c.globalTrajectoryWithSchedule hT initial hn schedule t := by
  have hdist := (c.uniform_tracking_bound_of_yorke_delay hT initial hn schedule hρ hdelay hres hsmall).trans hbudget
  have ht := (ContinuousMap.dist_le (dist_nonneg.trans hdist)).mp hdist t
  rw [Real.dist_eq] at ht
  linarith [le_abs_self (c.referencePath t₀ T t - c.globalTrajectoryWithSchedule hT initial hn schedule t), href t]

end
end AANA.Dynamics.Feedback
