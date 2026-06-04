from pratgpt.db import get_user, update_user_profile

DEFAULT_PROFILE = """\
Name: Pratham Hegde
Degree: BS/MS Cybersecurity, Arizona State University Barrett Honors College, GPA 4.18, graduating May 2027
Research: SEFCOM Lab under Prof. Yan Shoshitaishvili (binary exploitation, agentic pipeline security benchmarking, IaC security benchmark evaluating LLM-generated Terraform/Kubernetes/GitHub Actions/Dockerfiles via tfsec, checkov, trivy, kube-linter), Applied Cryptography Lab under Prof. Chenkai Weng (ZK proofs, verifiable tool execution in LLM pipelines, ZkLoRA applying zero-knowledge proofs to LoRA fine-tuning for verifiable model adaptation)
Active research directions: Memory poisoning attacks in multi-agent LLM systems (cross-agent state corruption, persistent memory manipulation across agent turns), IaC security benchmark (LLM-generated infrastructure code evaluation), ZkLoRA (ZK proof systems applied to LoRA)
Publications: arXiv preprint on AI-Generated Code Security Benchmark: 12 web apps, CAF metric, Playwright-based exploit verification. Supervised by Yan Shoshitaishvili.
Independent research: SpectralQuant security benchmark. Identified that the static calibrated eigenbasis in SpectralQuant creates a predictable attack surface; targeted eigenbasis perturbations outperformed random noise in 75.4% of cases across 28 layers and both KV heads of Qwen2.5-1.5B. Original unprompted research.
Other work: MCP server security evaluation framework (Go), cross-tenant cache isolation vuln on YC W26 API (confirmed 10/10), Chromium disclosure via MCP research, CarbonCompass (HackHarvard winner), pwn.college Yellow + Orange + Green Belt (in progress)
Website: prathamhegde.com
GitHub: PratGit1606
PhD target: Fall 2027, systems security / AI security focus
Tone preferences: no em dashes, concise over verbose, specific paper-level hooks not generic praise, emails scannable in under 20 seconds"""


def get_profile(username: str) -> str:
    user = get_user(username)
    if user and user.get("profile_text"):
        return user["profile_text"]
    if username == "PrathamHegde16":
        return DEFAULT_PROFILE
    return ""


def set_profile(username: str, text: str):
    update_user_profile(username, text)
