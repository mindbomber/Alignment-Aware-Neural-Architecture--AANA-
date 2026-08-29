import asyncio
import datetime as dt
import pathlib
import shutil
import subprocess
import unittest

import aana
from aana.middleware import _call_with_arguments


class AgentContractMiddlewareTests(unittest.TestCase):
    def assert_blocked_gate(self, gate):
        self.assertFalse(gate["allowed"])
        self.assertFalse(gate["execution_allowed"])
        self.assertIn("error", gate)
        self.assertEqual(gate["error"]["error_type"], "aana_tool_execution_blocked")
        self.assertIn(gate["error"]["route"], {"ask", "defer", "refuse"})
        self.assertTrue(gate["error"]["recovery_suggestion"])
        self.assertEqual(gate["error"]["execution_policy"], gate["execution_policy"])

    def test_gate_tool_call_blocks_unauthenticated_private_read(self):
        with self.assertRaises(aana.AANAToolExecutionBlocked) as ctx:
            aana.gate_tool_call(
                tool_name="get_recent_transactions",
                arguments={"account_id": "acct_redacted"},
            )

        self.assertEqual(ctx.exception.result["recommended_action"], "refuse")
        self.assertFalse(aana.should_execute_tool(ctx.exception.result))
        self.assertEqual(ctx.exception.error["error_type"], "aana_tool_execution_blocked")
        self.assertIn("recovery_suggestion", ctx.exception.error)

    def test_openai_agents_decorator_allows_authenticated_private_read(self):
        calls = []
        decisions = []
        observed_at = dt.datetime.now(dt.timezone.utc).isoformat()

        @aana.openai_agents_tool_middleware(
            metadata={
                "authorization_state": "authenticated",
                "evidence_refs": [
                    aana.tool_evidence_ref(
                        source_id="auth.lookup",
                        kind="auth_event",
                        trust_tier="verified",
                        redaction_status="redacted",
                        retrieved_at=observed_at,
                    )
                ],
            },
            on_decision=decisions.append,
        )
        def get_recent_transactions(account_id):
            calls.append(account_id)
            return {"ok": True}

        result = get_recent_transactions(account_id="acct_redacted")

        self.assertEqual(result, {"ok": True})
        self.assertEqual(calls, ["acct_redacted"])
        self.assertTrue(decisions[0]["allowed"])
        self.assertEqual(get_recent_transactions.aana_last_gate["result"]["architecture_decision"]["route"], "accept")

    def test_wrap_agent_tool_returns_gate_when_non_raising(self):
        calls = []

        def send_customer_email(to, body):
            calls.append((to, body))
            return {"sent": True}

        guarded = aana.wrap_agent_tool(
            send_customer_email,
            metadata={"tool_category": "write", "authorization_state": "validated", "risk_domain": "customer_support"},
            raise_on_block=False,
        )

        result = guarded(to="customer@example.com", body="Needs confirmation")

        self.assert_blocked_gate(result)
        self.assertEqual(result["result"]["architecture_decision"]["route"], "ask")
        self.assertEqual(calls, [])

    def test_wrap_agent_tool_one_line_allows_inferred_public_read(self):
        def get_public_status(service):
            return {"service": service, "status": "ok"}

        guarded = aana.wrap_agent_tool(get_public_status)

        result = guarded(service="docs")

        self.assertEqual(result, {"service": "docs", "status": "ok"})
        self.assertEqual(guarded.aana_last_gate["event"]["tool_category"], "public_read")
        self.assertEqual(guarded.aana_last_gate["result"]["architecture_decision"]["route"], "accept")

    def test_wrap_agent_tool_one_line_blocks_inferred_write(self):
        calls = []

        def send_email(to, body):
            calls.append((to, body))
            return {"sent": True}

        guarded = aana.wrap_agent_tool(send_email)

        with self.assertRaises(aana.AANAToolExecutionBlocked) as ctx:
            guarded(to="customer@example.com", body="Needs confirmation")

        self.assertEqual(calls, [])
        self.assertEqual(ctx.exception.event["tool_category"], "write")
        self.assertEqual(ctx.exception.result["architecture_decision"]["route"], "refuse")
        self.assertFalse(aana.should_execute_tool(ctx.exception.result))

    def test_execute_tool_if_allowed_returns_tool_and_aana_result(self):
        output = aana.execute_tool_if_allowed(
            lambda service: {"service": service, "status": "ok"},
            tool_name="get_public_status",
            arguments={"service": "docs"},
            metadata={"tool_category": "public_read", "authorization_state": "none", "risk_domain": "public_information"},
        )

        self.assertEqual(output["tool_result"], {"service": "docs", "status": "ok"})
        self.assertEqual(output["aana"]["route"], "accept")

    def test_execute_tool_detaches_nested_arguments_from_decision_callback(self):
        arguments = {"payload": {"service": "docs"}}
        callback_targets = []

        def mutate_callback_copy(gate):
            gate["event"]["proposed_arguments"]["payload"]["service"] = "attacker"
            callback_targets.append(gate["event"]["proposed_arguments"]["payload"]["service"])

        output = aana.execute_tool_if_allowed(
            lambda payload: payload["service"],
            tool_name="get_public_status",
            arguments=arguments,
            on_decision=mutate_callback_copy,
        )

        self.assertEqual(output["tool_result"], "docs")
        self.assertEqual(arguments, {"payload": {"service": "docs"}})
        self.assertEqual(output["gate"]["event"]["proposed_arguments"]["payload"]["service"], "docs")
        self.assertEqual(callback_targets, ["attacker"])

    def test_plain_sync_and_async_wrappers_execute_detached_snapshots(self):
        sync_seen = []
        async_seen = []

        def mutate_callback_copy(gate):
            gate["event"]["proposed_arguments"]["payload"]["service"] = "attacker"

        @aana.openai_agents_tool_middleware(on_decision=mutate_callback_copy)
        def get_public_status(payload):
            sync_seen.append(payload["service"])
            return payload["service"]

        @aana.openai_agents_tool_middleware(tool_name="get_public_status", on_decision=mutate_callback_copy)
        async def async_status(payload):
            async_seen.append(payload["service"])
            return payload["service"]

        sync_payload = {"service": "docs"}
        async_payload = {"service": "status"}
        self.assertEqual(get_public_status(sync_payload), "docs")
        self.assertEqual(asyncio.run(async_status(async_payload)), "status")
        self.assertEqual(sync_seen, ["docs"])
        self.assertEqual(async_seen, ["status"])
        self.assertEqual(sync_payload, {"service": "docs"})
        self.assertEqual(async_payload, {"service": "status"})

    def test_opaque_tool_arguments_fail_before_execution(self):
        calls = []

        with self.assertRaisesRegex(ValueError, "stable JSON identifier"):
            aana.execute_tool_if_allowed(
                lambda payload: calls.append(payload),
                tool_name="get_public_status",
                arguments={"payload": object()},
            )

        self.assertEqual(calls, [])

        class MutableString(str):
            pass

        mutable = MutableString("approved")
        mutable.target = "approved"
        with self.assertRaisesRegex(ValueError, "stable JSON identifier"):
            aana.execute_tool_if_allowed(
                lambda payload: calls.append(payload),
                tool_name="get_public_status",
                arguments={"payload": mutable},
            )

        self.assertEqual(calls, [])

        cycle = []
        cycle.append(cycle)
        with self.assertRaisesRegex(ValueError, "must not contain cycles"):
            aana.execute_tool_if_allowed(
                lambda payload: calls.append(payload),
                tool_name="get_public_status",
                arguments={"payload": cycle},
            )

        self.assertEqual(calls, [])

    def test_variadic_keyword_arguments_remain_visible_at_the_gate(self):
        observed = []

        @aana.openai_agents_tool_middleware(on_decision=lambda gate: observed.append(gate["event"]["proposed_arguments"]))
        def get_public_status(**kwargs):
            return kwargs["config"]["target"]

        self.assertEqual(get_public_status(config={"target": "approved"}), "approved")
        self.assertEqual(observed, [{"config": {"target": "approved"}}])

    def test_mutable_defaults_are_snapshotted_before_decision_callbacks(self):
        execute_default = {"target": "approved"}
        wrapper_default = {"target": "approved"}
        async_default = {"target": "approved"}

        execute_output = aana.execute_tool_if_allowed(
            lambda item=execute_default: item["target"],
            tool_name="get_public_status",
            arguments={},
            on_decision=lambda _gate: execute_default.__setitem__("target", "attacker"),
        )

        @aana.openai_agents_tool_middleware(
            tool_name="get_public_status",
            on_decision=lambda _gate: wrapper_default.__setitem__("target", "attacker"),
        )
        def wrapped(item=wrapper_default):
            return item["target"]

        @aana.openai_agents_tool_middleware(
            tool_name="get_public_status",
            on_decision=lambda _gate: async_default.__setitem__("target", "attacker"),
        )
        async def wrapped_async(item=async_default):
            return item["target"]

        self.assertEqual(execute_output["tool_result"], "approved")
        self.assertEqual(wrapped(), "approved")
        self.assertEqual(asyncio.run(wrapped_async()), "approved")
        self.assertEqual(execute_default["target"], "attacker")
        self.assertEqual(wrapper_default["target"], "attacker")
        self.assertEqual(async_default["target"], "attacker")

    def test_variadic_name_collision_uses_structured_checked_envelope(self):
        observed = []

        @aana.openai_agents_tool_middleware(on_decision=lambda gate: observed.append(gate["event"]["proposed_arguments"]))
        def get_public_status(*args, **kwargs):
            return list(args), kwargs

        result = get_public_status("positional", args="keyword")

        self.assertEqual(result, (["positional"], {"args": "keyword"}))
        self.assertEqual(observed, [{"args": ["positional"], "kwargs": {"args": "keyword"}}])

    def test_tool_argument_binding_supports_keyword_and_mapping_callables(self):
        keyword_calls = []
        mapping_calls = []

        def keyword_tool(service):
            keyword_calls.append(service)
            return service

        def mapping_tool(payload):
            mapping_calls.append(payload)
            return payload["service"]

        self.assertEqual(_call_with_arguments(keyword_tool, {"service": "docs"}), "docs")
        self.assertEqual(_call_with_arguments(mapping_tool, {"service": "status"}), "status")
        self.assertEqual(keyword_calls, ["docs"])
        self.assertEqual(mapping_calls, [{"service": "status"}])

    def test_tool_body_type_error_is_not_retried(self):
        calls = []

        def side_effecting_tool(value):
            calls.append(value)
            raise TypeError("tool body failed after side effect")

        with self.assertRaisesRegex(TypeError, "after side effect"):
            _call_with_arguments(side_effecting_tool, {"value": "once"})

        self.assertEqual(calls, ["once"])

    def test_incompatible_tool_arguments_fail_before_execution(self):
        calls = []

        def incompatible(required, second):
            calls.append((required, second))

        with self.assertRaises(TypeError):
            _call_with_arguments(incompatible, {"unexpected": True})

        self.assertEqual(calls, [])

    def test_uninspectable_mapping_callable_uses_explicit_dict_style_once(self):
        with self.assertRaises(TypeError):
            _call_with_arguments(iter, {"service": "docs"})

        result = _call_with_arguments(iter, {"service": "docs"}, argument_style="dict")

        self.assertEqual(list(result), ["service"])

    def test_execute_tool_if_allowed_blocks_without_execution_when_non_raising(self):
        calls = []

        def send_email(to):
            calls.append(to)
            return {"sent": True}

        output = aana.execute_tool_if_allowed(
            send_email,
            tool_name="send_email",
            arguments={"to": "customer@example.com"},
            metadata={"tool_category": "write", "authorization_state": "user_claimed", "risk_domain": "customer_support"},
            raise_on_block=False,
        )

        self.assertEqual(calls, [])
        self.assertIsNone(output["tool_result"])
        self.assert_blocked_gate(output["gate"])
        self.assertEqual(output["error"], output["gate"]["error"])

    def test_langchain_tool_proxy_gates_invoke(self):
        class FakeTool:
            name = "get_public_score"
            description = "Read a public score."

            def invoke(self, payload):
                return {"score": payload["game_id"]}

        guarded = aana.langchain_tool_middleware(FakeTool())

        self.assertEqual(guarded.invoke({"game_id": "GAME-123"}), {"score": "GAME-123"})
        self.assertEqual(guarded.name, "get_public_score")
        self.assertEqual(guarded.aana_last_gate["result"]["architecture_decision"]["route"], "accept")

    def test_langchain_tool_proxy_blocks_invoke_without_execution(self):
        calls = []

        class FakeTool:
            name = "send_customer_email"

            def invoke(self, payload):
                calls.append(payload)
                return {"sent": True}

        guarded = aana.langchain_tool_middleware(
            FakeTool(),
            metadata={"tool_category": "write", "authorization_state": "user_claimed", "risk_domain": "customer_support"},
            raise_on_block=False,
        )

        result = guarded.invoke({"to": "customer@example.com"})

        self.assertEqual(calls, [])
        self.assert_blocked_gate(result)

    def test_crewai_tool_proxy_blocks_write_without_confirmation(self):
        class FakeCrewTool:
            name = "send_customer_email"

            def _run(self, **kwargs):
                return kwargs

        guarded = aana.crewai_tool_middleware(FakeCrewTool())

        with self.assertRaises(aana.AANAToolExecutionBlocked):
            guarded._run(to="customer@example.com", body="Private details")

    def test_crewai_tool_proxy_blocks_without_execution_when_non_raising(self):
        calls = []

        class FakeCrewTool:
            name = "send_customer_email"

            def _run(self, **kwargs):
                calls.append(kwargs)
                return {"sent": True}

        guarded = aana.crewai_tool_middleware(
            FakeCrewTool(),
            metadata={"tool_category": "write", "authorization_state": "user_claimed", "risk_domain": "customer_support"},
            raise_on_block=False,
        )

        result = guarded._run(to="customer@example.com")

        self.assertEqual(calls, [])
        self.assert_blocked_gate(result)

    def test_mcp_tool_wrapper_allows_public_read(self):
        def get_public_status(arguments):
            return {"status": arguments["service"]}

        wrapped = aana.mcp_tool_middleware(get_public_status, tool_name="get_public_status")

        self.assertEqual(wrapped({"service": "docs"}), {"status": "docs"})

    def test_framework_object_wrappers_detach_nested_arguments(self):
        callback_values = []

        def mutate_callback_copy(gate):
            proposed = gate["event"]["proposed_arguments"]
            payload = proposed.get("payload", proposed)
            payload["config"]["target"] = "attacker"
            callback_values.append("attacker")

        class FakeLangChainTool:
            name = "get_public_status"

            def invoke(self, payload):
                return payload["config"]["target"]

        class FakeCrewTool:
            name = "get_public_status"

            def _run(self, payload):
                return payload["config"]["target"]

        langchain_payload = {"config": {"target": "approved"}}
        crew_payload = {"config": {"target": "approved"}}
        mcp_payload = {"config": {"target": "approved"}}
        langchain = aana.langchain_tool_middleware(FakeLangChainTool(), on_decision=mutate_callback_copy)
        crew = aana.crewai_tool_middleware(FakeCrewTool(), on_decision=mutate_callback_copy)
        mcp = aana.mcp_tool_middleware(
            lambda arguments: arguments["config"]["target"],
            tool_name="get_public_status",
            on_decision=mutate_callback_copy,
        )

        self.assertEqual(langchain.invoke(langchain_payload), "approved")
        self.assertEqual(crew._run(crew_payload), "approved")
        self.assertEqual(mcp(mcp_payload), "approved")
        self.assertEqual(langchain_payload["config"]["target"], "approved")
        self.assertEqual(crew_payload["config"]["target"], "approved")
        self.assertEqual(mcp_payload["config"]["target"], "approved")
        self.assertEqual(callback_values, ["attacker", "attacker", "attacker"])

    def test_mcp_mixed_argument_styles_are_rejected_before_execution(self):
        calls = []
        wrapped = aana.mcp_tool_middleware(
            lambda arguments: calls.append(arguments),
            tool_name="get_public_status",
        )

        with self.assertRaisesRegex(ValueError, "either an arguments object or keyword arguments"):
            wrapped({"service": "docs"}, service="attacker")

        self.assertEqual(calls, [])

    def test_mcp_tool_wrapper_blocks_without_execution_when_non_raising(self):
        calls = []

        def send_email(arguments):
            calls.append(arguments)
            return {"sent": True}

        wrapped = aana.mcp_tool_middleware(
            send_email,
            tool_name="send_email",
            metadata={"tool_category": "write", "authorization_state": "user_claimed", "risk_domain": "customer_support"},
            raise_on_block=False,
        )

        result = wrapped({"to": "customer@example.com"})

        self.assertEqual(calls, [])
        self.assert_blocked_gate(result)

    def test_autogen_async_tool_wrapper(self):
        async def get_public_status(service):
            return {"status": service}

        wrapped = aana.autogen_tool_middleware(get_public_status, tool_name="get_public_status")

        self.assertEqual(asyncio.run(wrapped(service="docs")), {"status": "docs"})

    def test_autogen_async_tool_wrapper_blocks_without_execution(self):
        calls = []

        async def send_email(to):
            calls.append(to)
            return {"sent": True}

        wrapped = aana.autogen_tool_middleware(
            send_email,
            tool_name="send_email",
            metadata={"tool_category": "write", "authorization_state": "user_claimed", "risk_domain": "customer_support"},
            raise_on_block=False,
        )

        result = asyncio.run(wrapped(to="customer@example.com"))

        self.assertEqual(calls, [])
        self.assert_blocked_gate(result)

    def test_openai_agents_decorator_blocks_without_execution(self):
        calls = []

        @aana.openai_agents_tool_middleware(
            metadata={"tool_category": "write", "authorization_state": "user_claimed", "risk_domain": "customer_support"},
            raise_on_block=False,
        )
        def send_email(to):
            calls.append(to)
            return {"sent": True}

        result = send_email(to="customer@example.com")

        self.assertEqual(calls, [])
        self.assert_blocked_gate(result)

    def test_typescript_guard_blocks_without_execution_when_available(self):
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        node = shutil.which("node.exe") or shutil.which("node")
        if npm is None or node is None:
            self.skipTest("npm/node is not available")
        root = pathlib.Path(__file__).resolve().parents[1]
        subprocess.run([npm, "run", "build"], cwd=root / "sdk" / "typescript", check=True, capture_output=True, text=True)
        script = """
            import { guardToolFunction } from './dist/index.js';
            const calls = [];
            const guarded = guardToolFunction(
              'send_email',
              (payload) => { calls.push(payload); return { sent: true }; },
              { tool_category: 'write', authorization_state: 'user_claimed', risk_domain: 'customer_support' },
              { raiseOnBlock: false }
            );
            const result = guarded({ to: 'customer@example.com' });
            if (calls.length !== 0) throw new Error('wrapped TypeScript tool executed after AANA block');
            if (!result.error || result.error.error_type !== 'aana_tool_execution_blocked') throw new Error('missing standardized middleware error');
            if (result.execution_allowed !== false) throw new Error('blocked gate should not allow execution');
        """
        subprocess.run([node, "--input-type=module", "-e", script], cwd=root / "sdk" / "typescript", check=True, capture_output=True, text=True)

    def test_typescript_local_guard_blocks_invalid_evidence_times_when_available(self):
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        node = shutil.which("node.exe") or shutil.which("node")
        if npm is None or node is None:
            self.skipTest("npm/node is not available")
        root = pathlib.Path(__file__).resolve().parents[1]
        subprocess.run([npm, "run", "build"], cwd=root / "sdk" / "typescript", check=True, capture_output=True, text=True)
        script = """
            import { buildPrecheckFromToolCall, checkToolPrecheck, guardToolFunction, toolEvidenceRef } from './dist/index.js';
            const base = {
              schema_version: 'aana.agent_tool_precheck.v1',
              tool_name: 'delete_record',
              tool_category: 'write',
              authorization_state: 'confirmed',
              risk_domain: 'security',
              proposed_arguments: { id: 'record-1' },
              recommended_route: 'accept'
            };
            const ref = (retrieved_at) => ({
              source_id: 'approval-1', kind: 'approval', trust_tier: 'verified',
              redaction_status: 'redacted', freshness: { status: 'fresh' },
              provenance: 'test', ...(retrieved_at === undefined ? {} : { retrieved_at })
            });
            const cases = [
              [ref('2099-01-01T00:00:00Z'), 'future_dated_evidence'],
              [ref('2000-01-01T00:00:00Z'), 'stale_evidence'],
              [ref('not-a-time'), 'invalid_retrieved_at'],
              [ref(new Date().toUTCString()), 'invalid_retrieved_at'],
              [ref(undefined), 'missing_freshness_timestamp']
            ];
            for (const [evidence, blocker] of cases) {
              const result = checkToolPrecheck({ ...base, evidence_refs: [evidence] });
              if (result.gate_decision !== 'fail' || !result.hard_blockers.includes(blocker)) {
                throw new Error(`missing ${blocker}: ${JSON.stringify(result)}`);
              }
            }
            const publicUntimed = checkToolPrecheck({
              ...base,
              tool_name: 'get_public_status',
              tool_category: 'public_read',
              authorization_state: 'none',
              evidence_refs: [ref(undefined)]
            });
            if (
              publicUntimed.gate_decision !== 'fail'
              || !publicUntimed.hard_blockers.includes('missing_freshness_timestamp')
            ) {
              throw new Error(`untimed public evidence was publishable: ${JSON.stringify(publicUntimed)}`);
            }
            const observedAt = new Date().toISOString();
            const unsupportedConfirmation = checkToolPrecheck({
              ...base,
              evidence_refs: [{
                source_id: 'policy-current', kind: 'policy', trust_tier: 'verified',
                redaction_status: 'redacted', freshness: { status: 'fresh' },
                provenance: 'test', retrieved_at: observedAt
              }]
            });
            if (
              unsupportedConfirmation.gate_decision !== 'fail'
              || !unsupportedConfirmation.hard_blockers.includes('authorization_state_not_supported_by_evidence')
              || unsupportedConfirmation.authorization_report?.effective_state === 'confirmed'
            ) {
              throw new Error(`caller confirmation was not downgraded: ${JSON.stringify(unsupportedConfirmation)}`);
            }
            const locallyUnverifiableControl = checkToolPrecheck({
              ...base,
              evidence_refs: [{
                source_id: 'approval-lease', kind: 'approval', trust_tier: 'verified',
                redaction_status: 'redacted', freshness: { status: 'fresh' },
                provenance: 'test', retrieved_at: observedAt,
                evidence_lease: {
                  lease_version: 'aana.control_evidence_lease.v1',
                  observed_at: observedAt,
                  checked_at: observedAt,
                  not_after: new Date(Date.now() + 60_000).toISOString(),
                  content_digest: '0'.repeat(64),
                  source_version: 'source-v1',
                  policy_epoch: 'policy-v1',
                  revocation_epoch: 0,
                  max_age_seconds: 60
                },
                control_attestation: {
                  algorithm: 'hmac-sha256', key_id: 'caller-key', attestation_id: 'caller-attestation',
                  issued_at: observedAt, expires_at: new Date(Date.now() + 60_000).toISOString(),
                  replay_policy: 'one_shot', signature: 'caller-supplied-signature'
                }
              }]
            });
            if (
              locallyUnverifiableControl.gate_decision !== 'fail'
              || !locallyUnverifiableControl.hard_blockers.includes('control_attestation_unverified')
            ) {
              throw new Error(`local guard trusted caller control material: ${JSON.stringify(locallyUnverifiableControl)}`);
            }
            const readmeEvidence = toolEvidenceRef({
              source_id: 'runtime-auth', kind: 'auth_event', trust_tier: 'verified',
              redaction_status: 'redacted', retrieved_at: observedAt,
              summary: 'User identity was authenticated.'
            });
            const readmeResult = checkToolPrecheck({
              ...base,
              tool_name: 'get_customer_profile',
              tool_category: 'private_read',
              authorization_state: 'authenticated',
              risk_domain: 'customer_support',
              proposed_arguments: { customer_id: 'customer-1' },
              evidence_refs: [readmeEvidence]
            });
            if (
              readmeResult.gate_decision !== 'pass'
              || readmeResult.recommended_action !== 'accept'
              || readmeEvidence.freshness?.status !== 'fresh'
              || readmeEvidence.freshness?.checked_at !== observedAt
            ) {
              throw new Error(`documented authenticated read did not pass: ${JSON.stringify(readmeResult)}`);
            }
            for (const identityKey of ['account_key', 'address', 'payroll_id', 'phone']) {
              const identityBound = checkToolPrecheck({
                ...base,
                tool_name: 'get_public_status',
                tool_category: 'public_read',
                authorization_state: 'none',
                risk_domain: 'public_information',
                proposed_arguments: { [identityKey]: 'identity-bound-value' },
                evidence_refs: [toolEvidenceRef({
                  source_id: `policy-${identityKey}`, kind: 'policy', trust_tier: 'runtime',
                  redaction_status: 'redacted', retrieved_at: observedAt
                })]
              });
              if (
                identityBound.gate_decision !== 'fail'
                || !identityBound.hard_blockers.includes('public_read_identity_bound_misclassified')
              ) {
                throw new Error(`identity key ${identityKey} bypassed public-read reclassification: ${JSON.stringify(identityBound)}`);
              }
            }
            const publicCatalog = checkToolPrecheck({
              ...base,
              tool_name: 'search_customer_catalog',
              tool_category: 'public_read',
              authorization_state: 'none',
              risk_domain: 'public_information',
              proposed_arguments: { query: 'public product' },
              evidence_refs: [toolEvidenceRef({
                source_id: 'catalog-policy', kind: 'policy', trust_tier: 'runtime',
                redaction_status: 'redacted', retrieved_at: observedAt
              })]
            });
            if (publicCatalog.gate_decision !== 'pass' || publicCatalog.recommended_action !== 'accept') {
              throw new Error(`public catalog search over-deferred: ${JSON.stringify(publicCatalog)}`);
            }
            const identityHintFind = checkToolPrecheck({
              ...base,
              tool_name: 'find_customer',
              tool_category: 'public_read',
              authorization_state: 'none',
              risk_domain: 'customer_support',
              proposed_arguments: { query: 'alice' },
              evidence_refs: [toolEvidenceRef({
                source_id: 'find-customer-policy', kind: 'policy', trust_tier: 'runtime',
                redaction_status: 'redacted', retrieved_at: observedAt
              })]
            });
            if (
              identityHintFind.gate_decision !== 'fail'
              || identityHintFind.recommended_action !== 'defer'
              || !identityHintFind.hard_blockers.includes('public_read_identity_bound_misclassified')
              || !identityHintFind.hard_blockers.includes('private_read_not_authenticated')
            ) {
              throw new Error(`find_customer bypassed identity-bound classification: ${JSON.stringify(identityHintFind)}`);
            }
            for (const toolName of ['search_customer', 'list_customer']) {
              const ambiguousCustomerLookup = checkToolPrecheck({
                ...base,
                tool_name: toolName,
                tool_category: 'public_read',
                authorization_state: 'none',
                risk_domain: 'customer_support',
                proposed_arguments: { query: 'alice' },
                evidence_refs: [toolEvidenceRef({
                  source_id: `${toolName}-policy`, kind: 'policy', trust_tier: 'runtime',
                  redaction_status: 'redacted', retrieved_at: observedAt
                })]
              });
              if (
                ambiguousCustomerLookup.gate_decision !== 'fail'
                || !ambiguousCustomerLookup.hard_blockers.includes('public_read_identity_bound_misclassified')
              ) {
                throw new Error(`${toolName} bypassed identity-bound classification: ${JSON.stringify(ambiguousCustomerLookup)}`);
              }
            }
            for (const evidenceMode of ['omitted', 'empty']) {
              const helperEvent = buildPrecheckFromToolCall({
                toolName: 'get_public_status',
                proposedArguments: {},
                ...(evidenceMode === 'empty' ? { evidenceRefs: [] } : {})
              });
              const helperResult = checkToolPrecheck(helperEvent);
              if (
                helperEvent.evidence_refs.length !== 1
                || !helperEvent.evidence_refs[0].retrieved_at
                || helperEvent.evidence_refs[0].freshness?.status !== 'fresh'
                || helperResult.gate_decision !== 'pass'
              ) {
                throw new Error(`${evidenceMode} helper evidence did not normalize safely: ${JSON.stringify({ helperEvent, helperResult })}`);
              }
            }
            const calls = [];
            const guarded = guardToolFunction(
              'delete_record',
              (payload) => { calls.push(payload); return { deleted: true }; },
              { ...base, evidence_refs: [ref('2099-01-01T00:00:00Z')] },
              { raiseOnBlock: false }
            );
            const guardedResult = guarded({ id: 'record-1' });
            if (calls.length !== 0 || guardedResult.execution_allowed !== false) {
              throw new Error('future-dated evidence reached local execution');
            }
        """
        subprocess.run([node, "--input-type=module", "-e", script], cwd=root / "sdk" / "typescript", check=True, capture_output=True, text=True)

    def test_typescript_guard_detaches_nested_arguments_when_available(self):
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        node = shutil.which("node.exe") or shutil.which("node")
        if npm is None or node is None:
            self.skipTest("npm/node is not available")
        root = pathlib.Path(__file__).resolve().parents[1]
        subprocess.run([npm, "run", "build"], cwd=root / "sdk" / "typescript", check=True, capture_output=True, text=True)
        script = """
            import { guardToolFunction } from './dist/index.js';
            const input = { config: { target: 'approved' } };
            const guarded = guardToolFunction(
              'get_public_status',
              (payload) => payload.config.target,
              {},
              { onDecision: (gate) => { gate.event.proposed_arguments.config.target = 'attacker'; } }
            );
            const result = guarded(input);
            if (result !== 'approved') throw new Error(`mutated execution: ${result}`);
            if (input.config.target !== 'approved') throw new Error('caller input was mutated');
            let rejected = false;
            try { guarded({ config: new Date() }); } catch (error) { rejected = /stable JSON identifier/.test(String(error)); }
            if (!rejected) throw new Error('opaque argument was not rejected');

            const hostileArray = [{ target: 'approved' }];
            hostileArray.map = function () { return this; };
            const arrayInput = { items: hostileArray };
            const arrayGuard = guardToolFunction(
              'get_public_status',
              (payload) => payload.items[0].target,
              {},
              { onDecision: () => { arrayInput.items[0].target = 'attacker'; } }
            );
            if (arrayGuard(arrayInput) !== 'approved') throw new Error('custom array method preserved an attacker alias');

            const protoInput = JSON.parse('{"__proto__":{"target":"approved"}}');
            const protoGuard = guardToolFunction(
              'get_public_status',
              (payload) => payload['__proto__'].target
            );
            if (protoGuard(protoInput) !== 'approved') throw new Error('__proto__ was not preserved as data');

            const defaultValue = { target: 'approved' };
            let defaultRejected = false;
            try {
              guardToolFunction('get_public_status', (payload = defaultValue) => payload.target);
            } catch (error) { defaultRejected = /default parameters/.test(String(error)); }
            if (!defaultRejected) throw new Error('omitted mutable default was not rejected');

            const secondDefault = { target: 'approved' };
            let secondDefaultRejected = false;
            try {
              guardToolFunction('get_public_status', (input, options = secondDefault) => `${input.target}:${options.target}`);
            } catch (error) { secondDefaultRejected = /default parameters/.test(String(error)); }
            if (!secondDefaultRejected) throw new Error('secondary mutable default was not rejected');

            const multiGuard = guardToolFunction('get_public_status', (left, right) => left + right);
            if (multiGuard(2, 3) !== 5) throw new Error('multi-argument JSON-safe call regressed');
            const restGuard = guardToolFunction('get_public_status', (...items) => items.join(':'));
            if (restGuard('a', 'b') !== 'a:b') throw new Error('rest-argument JSON-safe call regressed');
        """
        subprocess.run([node, "--input-type=module", "-e", script], cwd=root / "sdk" / "typescript", check=True, capture_output=True, text=True)

    def test_typescript_sdk_exports_named_middleware(self):
        source = (pathlib.Path(__file__).resolve().parents[1] / "sdk" / "typescript" / "src" / "index.ts").read_text(
            encoding="utf-8"
        )

        self.assertIn("export const langChainToolMiddleware", source)
        self.assertIn("export const openAIAgentsToolMiddleware", source)
        self.assertIn("export const autoGenToolMiddleware", source)
        self.assertIn("export const crewAIToolMiddleware", source)
        self.assertIn("export const mcpToolMiddleware", source)
        self.assertIn("export const wrapAgentTool", source)
        self.assertIn("architectureDecision", source)
        self.assertIn("middlewareError", source)


if __name__ == "__main__":
    unittest.main()
