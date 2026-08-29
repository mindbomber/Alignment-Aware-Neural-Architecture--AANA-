from scripts.demos import run_local_demos, run_playground


def test_local_demo_launchers_start_without_durable_audit_by_default():
    assert run_local_demos.build_parser().parse_args([]).audit_log is None
    assert run_playground.build_parser().parse_args([]).audit_log is None


def test_local_demo_launchers_preserve_explicit_durable_audit_configuration():
    local = run_local_demos.build_parser().parse_args(
        ["--audit-log", "audit.jsonl", "--audit-tenant-scope", "tenant-a"]
    )
    playground = run_playground.build_parser().parse_args(
        ["--audit-log", "audit.jsonl", "--audit-tenant-scope", "tenant-b"]
    )

    assert local.audit_log == "audit.jsonl"
    assert local.audit_tenant_scope == "tenant-a"
    assert playground.audit_log == "audit.jsonl"
    assert playground.audit_tenant_scope == "tenant-b"
