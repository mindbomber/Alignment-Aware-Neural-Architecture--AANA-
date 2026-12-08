import AanaDynamics
import Mathlib.Analysis.Normed.Lp.ProdLp
import Mathlib.Topology.ContinuousMap.Compact

open MeasureTheory

namespace AANA.Dynamics

/-- Initial value and surplus on the closed time interval, with the sum norm. -/
abbrev SolutionData (t₀ T : ℝ) :=
  WithLp 1 (ℝ × Lp ℝ 1 (volume.restrict (Set.Icc t₀ T)))

/-- The alignment solution with the given initial value and L¹ surplus. -/
noncomputable def solutionMap {t₀ T : ℝ} (hT : t₀ ≤ T) (x : SolutionData t₀ T) :
    C(Set.Icc t₀ T, ℝ) where
  toFun t := x.fst + ∫ u in t₀..(t : ℝ), x.snd u
  continuous_toFun := by
    have hint : IntegrableOn (fun u => x.snd u) (Set.uIcc t₀ T) := by
      rw [Set.uIcc_of_le hT]
      exact L1.integrable_coeFn x.snd
    have primitive := (intervalIntegral.continuousOn_primitive_interval hint).mono Set.Icc_subset_uIcc
    exact continuous_const.add primitive.restrict

theorem solutionMap_apply {t₀ T : ℝ} (hT : t₀ ≤ T) (x : SolutionData t₀ T) (t : Set.Icc t₀ T) :
    solutionMap hT x t = x.fst + ∫ u in t₀..(t : ℝ), x.snd u := rfl

@[simp] theorem solutionMap_initial {t₀ T : ℝ} (hT : t₀ ≤ T) (x : SolutionData t₀ T) :
    solutionMap hT x ⟨t₀, Set.left_mem_Icc.mpr hT⟩ = x.fst := by
  simp [solutionMap_apply]

theorem integral_to_time_congr {t₀ T : ℝ} (t : Set.Icc t₀ T) {f g : ℝ → ℝ}
    (h : f =ᵐ[volume.restrict (Set.Icc t₀ T)] g) :
    (∫ u in t₀..(t : ℝ), f u) = ∫ u in t₀..(t : ℝ), g u := by
  have ht₀ := Set.left_mem_Icc.mpr (t.property.1.trans t.property.2)
  have segment := Set.uIoc_subset_uIcc.trans (Set.uIcc_subset_Icc ht₀ t.property)
  exact intervalIntegral.integral_congr_ae_restrict (ae_restrict_of_ae_restrict_of_subset segment h)

/-- The map agrees at every interval time with the AANA trajectory for the same
    initial value and any representative of the same L¹ surplus. -/
theorem solutionMap_eq_of_trajectory {t₀ T : ℝ} (hT : t₀ ≤ T) (x : SolutionData t₀ T)
    {s : ℝ → Dynamics} {A : ℝ → ℝ} (sol : IsTrajectoryOn (Set.Icc t₀ T) s A)
    (initial : x.fst = A t₀)
    (surplus : (fun u => x.snd u) =ᵐ[volume.restrict (Set.Icc t₀ T)] fun u => (s u).correctionSurplus)
    (t : Set.Icc t₀ T) : solutionMap hT x t = A t := by
  have ht₀ := Set.left_mem_Icc.mpr hT
  have gain := alignment_gain_eq_integral_of_ae_dynamics (convex_Icc (𝕜 := ℝ) t₀ T) s
    sol.ac sol.dynamics ht₀ t.property t.property.1
  rw [solutionMap_apply, initial, integral_to_time_congr t surplus]
  change A t₀ + (∫ u in t₀..(t : ℝ), (s u).correctionCapacity - (s u).requiredCorrection) = A t
  rw [← gain]
  abel

private theorem intervalIntegrable_to_time {t₀ t T : ℝ} (ht : t ∈ Set.Icc t₀ T)
    (f : Lp ℝ 1 (volume.restrict (Set.Icc t₀ T))) :
    IntervalIntegrable (fun u => f u) volume t₀ t := by
  have hf : IntegrableOn (fun u => f u) (Set.Icc t₀ T) := L1.integrable_coeFn f
  exact (intervalIntegrable_iff_integrableOn_Icc_of_le ht.1).mpr
    (hf.mono_set (Set.Icc_subset_Icc le_rfl ht.2))

private theorem dist_primitive_le_l1 {t₀ t T : ℝ} (ht : t ∈ Set.Icc t₀ T)
    (f g : Lp ℝ 1 (volume.restrict (Set.Icc t₀ T))) :
    dist (∫ u in t₀..t, f u) (∫ u in t₀..t, g u) ≤ dist f g := by
  have segment : Set.Icc t₀ t ⊆ Set.Icc t₀ T := Set.Icc_subset_Icc le_rfl ht.2
  rw [Real.dist_eq, ← intervalIntegral.integral_sub (intervalIntegrable_to_time ht f)
    (intervalIntegrable_to_time ht g)]
  apply (intervalIntegral.abs_integral_le_integral_abs ht.1).trans
  rw [intervalIntegral.integral_of_le ht.1, L1.dist_eq_integral_dist]
  simp only [Real.dist_eq]
  exact setIntegral_mono_set ((L1.integrable_coeFn f).sub (L1.integrable_coeFn g)).abs
    (Filter.Eventually.of_forall fun u => abs_nonneg (f u - g u))
    (Filter.Eventually.of_forall fun _ hu => segment (Set.Ioc_subset_Icc_self hu))

/-- The solution map is 1-Lipschitz from the sum norm to the sup norm. -/
theorem solutionMap_lipschitzWith_one {t₀ T : ℝ} (hT : t₀ ≤ T) :
    LipschitzWith 1 (solutionMap hT) := by
  apply LipschitzWith.of_dist_le_mul
  intro x y
  rw [NNReal.coe_one, one_mul]
  apply (ContinuousMap.dist_le dist_nonneg).mpr
  intro t
  rw [solutionMap_apply, solutionMap_apply, WithLp.prod_dist_eq_of_L1]
  exact (dist_add_add_le _ _ _ _).trans
    (add_le_add le_rfl (dist_primitive_le_l1 t.property x.snd y.snd))

/-- The sup norm of the solution difference is bounded by the sum of the two input errors. -/
theorem solutionMap_norm_sub_le {t₀ T : ℝ} (hT : t₀ ≤ T) (x y : SolutionData t₀ T) :
    ‖solutionMap hT x - solutionMap hT y‖ ≤ |x.fst - y.fst| + ‖x.snd - y.snd‖ := by
  have h := (solutionMap_lipschitzWith_one hT).dist_le_mul x y
  rw [NNReal.coe_one, one_mul, WithLp.prod_dist_eq_of_L1, Real.dist_eq] at h
  simpa only [dist_eq_norm] using h

/-- The solution operator from initial values and L¹ surpluses to continuous trajectories. -/
noncomputable def solutionMapCLM {t₀ T : ℝ} (hT : t₀ ≤ T) :
    SolutionData t₀ T →L[ℝ] C(Set.Icc t₀ T, ℝ) where
  toFun := solutionMap hT
  map_add' x y := by
    ext t
    simp only [solutionMap_apply, ContinuousMap.add_apply, WithLp.add_fst, WithLp.add_snd]
    rw [integral_to_time_congr t (Lp.coeFn_add x.snd y.snd)]
    simp only [Pi.add_apply, intervalIntegral.integral_add
      (intervalIntegrable_to_time t.property x.snd) (intervalIntegrable_to_time t.property y.snd)]
    abel
  map_smul' c x := by
    ext t
    simp only [solutionMap_apply, ContinuousMap.smul_apply, WithLp.smul_fst, WithLp.smul_snd,
      RingHom.id_apply]
    rw [integral_to_time_congr t (Lp.coeFn_smul c x.snd)]
    simp only [Pi.smul_apply, intervalIntegral.integral_smul, smul_add]
  cont := (solutionMap_lipschitzWith_one hT).continuous

@[simp] theorem solutionMapCLM_apply {t₀ T : ℝ} (hT : t₀ ≤ T) (x : SolutionData t₀ T) :
    solutionMapCLM hT x = solutionMap hT x := rfl

/-- The operator norm is attained by the unit initial value with zero surplus. -/
theorem norm_solutionMapCLM {t₀ T : ℝ} (hT : t₀ ≤ T) : ‖solutionMapCLM hT‖ = 1 := by
  apply le_antisymm
  · exact (ContinuousLinearMap.opNorm_le_iff_lipschitz (f := solutionMapCLM hT) (K := 1)).mpr
      (solutionMap_lipschitzWith_one hT)
  · let x : SolutionData t₀ T := WithLp.toLp 1 (1, 0)
    have hx : ‖x‖ = 1 := by simp [x]
    let start : Set.Icc t₀ T := ⟨t₀, Set.left_mem_Icc.mpr hT⟩
    calc
      1 = ‖solutionMap hT x start‖ := by simp [start, x, WithLp.fst]
      _ ≤ ‖solutionMap hT x‖ := ContinuousMap.norm_coe_le_norm _ start
      _ ≤ ‖solutionMapCLM hT‖ := (solutionMapCLM hT).unit_le_opNorm x hx.le

end AANA.Dynamics
