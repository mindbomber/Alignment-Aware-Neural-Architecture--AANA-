import AanaSolutionMap

open MeasureTheory

namespace AANA.Dynamics

variable {t₀ T : ℝ}

/-- Absolute continuity on the interval, tested on the extension constant past each endpoint. -/
def acSubmodule (hT : t₀ ≤ T) : Submodule ℝ (Set.Icc t₀ T → ℝ) where
  carrier := {A | AbsolutelyContinuousOnInterval (Set.IccExtend hT A) t₀ T}
  zero_mem' := by
    change AbsolutelyContinuousOnInterval (fun _ => (0 : ℝ)) t₀ T
    exact (LipschitzWith.const (0 : ℝ)).lipschitzOnWith.absolutelyContinuousOnInterval
  add_mem' := by
    intro A B hA hB
    exact AbsolutelyContinuousOnInterval.add (f := Set.IccExtend hT A) (g := Set.IccExtend hT B) hA hB
  smul_mem' := by
    intro c A hA
    exact AbsolutelyContinuousOnInterval.const_smul (f := Set.IccExtend hT A) c hA

/-- Absolutely continuous interval functions with pointwise algebra. The norm below
    measures the initial value and the L¹ derivative. -/
def ACTrajectory (hT : t₀ ≤ T) := ↥(acSubmodule hT)

namespace ACTrajectory

variable {hT : t₀ ≤ T}

instance : CoeFun (ACTrajectory hT) (fun _ => Set.Icc t₀ T → ℝ) :=
  ⟨fun A => (show acSubmodule hT from A).val⟩

instance : AddCommGroup (ACTrajectory hT) := inferInstanceAs (AddCommGroup ↥(acSubmodule hT))
noncomputable instance : Module ℝ (ACTrajectory hT) := inferInstanceAs (Module ℝ ↥(acSubmodule hT))

def ofFun (A : Set.Icc t₀ T → ℝ) (hA : AbsolutelyContinuousOnInterval (Set.IccExtend hT A) t₀ T) :
    ACTrajectory hT := (⟨A, hA⟩ : acSubmodule hT)

/-- Restrict any real-line representative that is absolutely continuous on the interval. -/
def restrict (hT : t₀ ≤ T) (A : ℝ → ℝ) (hA : AbsolutelyContinuousOnInterval A t₀ T) :
    ACTrajectory hT :=
  ofFun (fun t => A t) (ac_of_eq_const_add_on (k := 0) hA (by
    intro t ht
    rw [Set.IccExtend_of_mem hT _ (Set.uIcc_of_le hT ▸ ht), zero_add]))

@[ext] theorem ext {A B : ACTrajectory hT} (h : ∀ t, A t = B t) : A = B :=
  Subtype.ext (funext h)

theorem absolutelyContinuous (A : ACTrajectory hT) :
    AbsolutelyContinuousOnInterval (Set.IccExtend hT A) t₀ T := (show acSubmodule hT from A).property

private theorem integrable_deriv (A : ACTrajectory hT) :
    IntegrableOn (deriv (Set.IccExtend hT A)) (Set.Icc t₀ T) :=
  (intervalIntegrable_iff_integrableOn_Icc_of_le hT).mp A.absolutelyContinuous.intervalIntegrable_deriv

/-- The almost-everywhere derivative as an L¹ equivalence class on the interval. -/
noncomputable def derivative (A : ACTrajectory hT) : Lp ℝ 1 (volume.restrict (Set.Icc t₀ T)) :=
  A.integrable_deriv.toL1 _

theorem derivative_ae_eq (A : ACTrajectory hT) :
    ⇑A.derivative =ᵐ[volume.restrict (Set.Icc t₀ T)] deriv (Set.IccExtend hT A) :=
  A.integrable_deriv.coeFn_toL1

/-- Every real-line representative agreeing on the interval gives the same L¹ derivative. -/
theorem derivative_ae_eq_of_eqOn (A : ACTrajectory hT) (F : ℝ → ℝ)
    (hF : ∀ t : Set.Icc t₀ T, A t = F t) :
    ⇑A.derivative =ᵐ[volume.restrict (Set.Icc t₀ T)] deriv F := by
  apply A.derivative_ae_eq.trans
  rw [← restrict_Ioo_eq_restrict_Icc]
  apply (ae_restrict_iff' measurableSet_Ioo).mpr
  apply Filter.Eventually.of_forall
  intro t ht
  apply Filter.EventuallyEq.deriv_eq
  filter_upwards [Icc_mem_nhds ht.1 ht.2] with u hu
  exact (Set.IccExtend_of_mem hT _ hu).trans (hF ⟨u, hu⟩)

end ACTrajectory

private theorem solution_intervalIntegrable (x : SolutionData t₀ T) (hT : t₀ ≤ T) :
    IntervalIntegrable (fun u => x.snd u) volume t₀ T :=
  (intervalIntegrable_iff_integrableOn_Icc_of_le hT).mpr (L1.integrable_coeFn x.snd)

private noncomputable def acSolution (hT : t₀ ≤ T) (x : SolutionData t₀ T) : ACTrajectory hT :=
  ACTrajectory.ofFun (solutionMap hT x) (by
    apply ac_of_eq_const_add_on
      ((solution_intervalIntegrable x hT).absolutelyContinuousOnInterval_intervalIntegral Set.left_mem_uIcc)
    intro u hu
    rw [Set.IccExtend_of_mem hT _ (Set.uIcc_of_le hT ▸ hu)]
    rfl)

private theorem derivative_acSolution (hT : t₀ ≤ T) (x : SolutionData t₀ T) :
    (acSolution hT x).derivative = x.snd := by
  apply Lp.ext
  apply ((acSolution hT x).derivative_ae_eq_of_eqOn
    (fun t => x.fst + ∫ u in t₀..t, x.snd u) (fun _ => rfl)).trans
  apply (ae_restrict_iff' measurableSet_Icc).mpr
  filter_upwards [(solution_intervalIntegrable x hT).ae_hasDerivAt_integral] with t hderiv ht
  exact ((hderiv (Set.Icc_subset_uIcc ht) t₀ Set.left_mem_uIcc).const_add x.fst).deriv

private noncomputable def initialAndDerivative {hT : t₀ ≤ T} (A : ACTrajectory hT) : SolutionData t₀ T :=
  WithLp.toLp 1 (A ⟨t₀, Set.left_mem_Icc.mpr hT⟩, A.derivative)

private noncomputable def solutionLinearEquiv (hT : t₀ ≤ T) : SolutionData t₀ T ≃ₗ[ℝ] ACTrajectory hT where
  toFun := acSolution hT
  map_add' x y := by
    apply ACTrajectory.ext
    exact fun t => DFunLike.congr_fun ((solutionMapCLM hT).map_add x y) t
  map_smul' c x := by
    apply ACTrajectory.ext
    exact fun t => DFunLike.congr_fun ((solutionMapCLM hT).map_smul c x) t
  invFun := initialAndDerivative
  left_inv x := WithLp.ofLp_injective 1 (Prod.ext (solutionMap_initial hT x) (derivative_acSolution hT x))
  right_inv A := by
    apply ACTrajectory.ext
    intro t
    change A ⟨t₀, Set.left_mem_Icc.mpr hT⟩ + (∫ u in t₀..(t : ℝ), A.derivative u) = A t
    rw [integral_to_time_congr t A.derivative_ae_eq]
    have segment : Set.uIcc t₀ (t : ℝ) ⊆ Set.uIcc t₀ T := by
      rw [Set.uIcc_of_le t.property.1, Set.uIcc_of_le hT]
      exact Set.Icc_subset_Icc le_rfl t.property.2
    rw [(A.absolutelyContinuous.mono segment).integral_deriv_eq_sub, Set.IccExtend_of_mem hT _ t.property,
      Set.IccExtend_of_mem hT _ (Set.left_mem_Icc.mpr hT)]
    abel

noncomputable instance (hT : t₀ ≤ T) : NormedAddCommGroup (ACTrajectory hT) :=
  NormedAddCommGroup.induced _ _ (solutionLinearEquiv hT).symm (solutionLinearEquiv hT).symm.injective

noncomputable instance (hT : t₀ ≤ T) : NormedSpace ℝ (ACTrajectory hT) :=
  NormedSpace.induced ℝ _ _ (solutionLinearEquiv hT).symm

theorem ACTrajectory.norm_eq {hT : t₀ ≤ T} (A : ACTrajectory hT) :
    ‖A‖ = |A ⟨t₀, Set.left_mem_Icc.mpr hT⟩| + ‖A.derivative‖ := by
  change ‖initialAndDerivative A‖ = _
  rw [WithLp.prod_norm_eq_of_L1, Real.norm_eq_abs]
  rfl

/-- Integration is a linear isometry onto all absolutely continuous trajectories. -/
noncomputable def solutionIsometryEquiv (hT : t₀ ≤ T) : SolutionData t₀ T ≃ₗᵢ[ℝ] ACTrajectory hT where
  toLinearEquiv := solutionLinearEquiv hT
  norm_map' x := by
    change ‖(solutionLinearEquiv hT).symm (solutionLinearEquiv hT x)‖ = ‖x‖
    rw [LinearEquiv.symm_apply_apply]

@[simp] theorem solutionIsometryEquiv_apply (hT : t₀ ≤ T) (x : SolutionData t₀ T) (t : Set.Icc t₀ T) :
    solutionIsometryEquiv hT x t = solutionMap hT x t := rfl

@[simp] theorem solutionIsometryEquiv_derivative (hT : t₀ ≤ T) (x : SolutionData t₀ T) :
    (solutionIsometryEquiv hT x).derivative = x.snd := derivative_acSolution hT x

@[simp] theorem solutionIsometryEquiv_symm_apply (hT : t₀ ≤ T) (A : ACTrajectory hT) :
    (solutionIsometryEquiv hT).symm A = WithLp.toLp 1 (A ⟨t₀, Set.left_mem_Icc.mpr hT⟩, A.derivative) := rfl

/-- Absolutely continuous trajectories form a real Banach space for the norm
    `|A(t₀)| + ‖A′‖₁`, by the solution isometry from the complete space of initial data. -/
instance ACTrajectory.completeSpace (hT : t₀ ≤ T) : CompleteSpace (ACTrajectory hT) :=
  (solutionIsometryEquiv hT).toIsometryEquiv.completeSpace_iff.mp inferInstance

namespace ACTrajectory

open Filter

/-- View an absolutely continuous trajectory as a continuous function with the sup norm. -/
noncomputable def inclusion (hT : t₀ ≤ T) : ACTrajectory hT →L[ℝ] C(Set.Icc t₀ T, ℝ) :=
  (solutionMapCLM hT).comp (solutionIsometryEquiv hT).symm.toContinuousLinearEquiv.toContinuousLinearMap

@[simp] theorem inclusion_apply (hT : t₀ ≤ T) (A : ACTrajectory hT) (t : Set.Icc t₀ T) :
    inclusion hT A t = A t :=
  congrArg (fun B : ACTrajectory hT => B t) ((solutionIsometryEquiv hT).apply_symm_apply A)

theorem norm_inclusion_le (hT : t₀ ≤ T) (A : ACTrajectory hT) : ‖inclusion hT A‖ ≤ ‖A‖ := calc
  _ ≤ ‖solutionMapCLM hT‖ * ‖(solutionIsometryEquiv hT).symm A‖ := (solutionMapCLM hT).le_opNorm _
  _ = ‖A‖ := by rw [norm_solutionMapCLM, one_mul, LinearIsometryEquiv.norm_map]

theorem inclusion_injective (hT : t₀ ≤ T) : Function.Injective (inclusion hT) := by
  intro A B h
  exact ACTrajectory.ext fun t => by simpa only [inclusion_apply] using DFunLike.congr_fun h t

/-- The algebraic equivalence onto the range, which inherits the ambient sup norm. -/
noncomputable def inclusionEquivRange (hT : t₀ ≤ T) :
    ACTrajectory hT ≃ₗ[ℝ] LinearMap.range (inclusion hT).toLinearMap :=
  LinearEquiv.ofInjective _ (inclusion_injective hT)

@[simp] theorem coe_inclusionEquivRange (hT : t₀ ≤ T) (A : ACTrajectory hT) :
    (inclusionEquivRange hT A : C(Set.Icc t₀ T, ℝ)) = inclusion hT A := rfl

variable {hT : t₀ ≤ T} {ι : Type*} {l : Filter ι} {Aₙ : ι → ACTrajectory hT} {A : ACTrajectory hT}

/-- Convergence in the trajectory norm is equivalent to convergence of the initial
    values in ℝ and of the almost-everywhere derivatives in L¹ on the interval. -/
theorem tendsto_iff_initial_and_derivative :
    Tendsto Aₙ l (nhds A) ↔
      Tendsto (fun n => Aₙ n ⟨t₀, Set.left_mem_Icc.mpr hT⟩) l (nhds (A ⟨t₀, Set.left_mem_Icc.mpr hT⟩)) ∧
      Tendsto (fun n => (Aₙ n).derivative) l (nhds A.derivative) := by
  let coords := (solutionIsometryEquiv hT).symm.toHomeomorph.trans (WithLp.homeomorphProd 1 ℝ _)
  exact coords.isInducing.tendsto_nhds_iff.trans (Prod.tendsto_iff (coords ∘ Aₙ) (coords A))

/-- Convergence in the trajectory norm implies uniform convergence on the closed interval. -/
theorem tendstoUniformly_of_tendsto (h : Tendsto Aₙ l (nhds A)) :
    TendstoUniformly (fun n t => Aₙ n t) A l := by
  have hsup := ((inclusion hT).continuous.tendsto A).comp h
  have hu := ContinuousMap.tendsto_iff_tendstoUniformly.mp hsup
  change TendstoUniformly (fun n t => inclusion hT (Aₙ n) t) (fun t => inclusion hT A t) l at hu
  simpa only [inclusion_apply] using hu

end ACTrajectory

end AANA.Dynamics
