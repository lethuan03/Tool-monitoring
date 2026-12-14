"""Kéo log của AWS CodePipeline khi một lần chạy bị lỗi (bật bằng GATE_CODEPIPELINE=<tên pipeline>).

CHỈ ĐỌC AWS. Log được đổi sang cùng dạng với log GitHub Actions (##[group]Run, ##[error], ===== AWS:) rồi đi tiếp
đúng đường cũ: logfilter lọc -> cireport gửi vào chủ đề -> /ai phân tích.
- Lỗi ở stage CodeBuild: log của build trên CloudWatch.
- Lỗi ở stage Deploy: lý do từ CodeDeploy, sự kiện ECS và task đã dừng.
"""
import datetime
import json
import logging
import os
import re
import urllib.error

import ai
import fetch_logs

log = logging.getLogger("merge-gate")

LOG_EVENTS = 3000        # số dòng cuối của log CodeBuild
MAX_SEEN = 100
BUILD_MARK = re.compile(r"^== (\d+\..*)$")                      # deploy/aws/build.sh in "== 1. Kiem tra ma nguon"
CONTAINER_LINE = re.compile(r"^\[Container\] [\d/]+ [\d:.]+\s*")


def make_clients(cfg):
    """Khoá đọc CodePipeline để riêng (GATE_CODEPIPELINE_*), không đụng khoá Bedrock."""
    import boto3
    from botocore.config import Config
    session = boto3.session.Session(aws_access_key_id=cfg["cp_key"] or None,
                                    aws_secret_access_key=cfg["cp_secret"] or None, region_name=cfg["cp_region"])
    config = Config(connect_timeout=10, read_timeout=30, retries={"total_max_attempts": 2})
    return lambda name: session.client(name, config=config)


def _iso(value):
    return value.isoformat() if isinstance(value, datetime.datetime) else str(value or "")


def _quote(key, text):
    """Dòng '"message": "..."' để logfilter nhận ra lý do AWS."""
    return f'"{key}": {json.dumps(" ".join(str(text).split())[:280], ensure_ascii=False)}'


def build_log(lines, reasons):
    """Log CodeBuild -> dạng GitHub: phần từ bước "== N." cuối cùng là output của step hỏng."""
    lines = [CONTAINER_LINE.sub("", line.rstrip()) for line in lines]
    start, step = 0, "CodeBuild"
    for i, line in enumerate(lines):
        mark = BUILD_MARK.match(line)
        if mark:
            start, step = i + 1, mark.group(1).strip()
    end = next((i for i in range(len(lines) - 1, start, -1) if lines[i].startswith("Phase complete:") and "FAILED" in lines[i]), len(lines))
    region = [line for line in lines[start:end] if not line.startswith(("Phase ", "Running command "))]
    errors = [f"##[error]{' '.join(reason.split())[:280]}" for reason in reasons[:3]]
    # Lặp lại sau dòng exit code: logfilter lấy lỗi trong log app (docker logs của build.sh) đưa lên đầu tin
    text = [f"##[group]Run {step}", "##[endgroup]", *region, *errors, "##[error]Process completed with exit code 1.", *region]
    return step, "\n".join(text) + "\n"


class CodePipelineMixin:
    """Dùng chung self.cfg, self.state, self.save, self.gh và queue_ci_reports của Gate."""

    def aws(self, name):
        if self.aws_clients is None:
            self.aws_clients = make_clients(self.cfg)
        return self.aws_clients(name)

    def pull_pipeline_logs(self):
        pipeline = self.cfg["codepipeline"]
        if not pipeline:
            return
        try:
            runs = self.aws("codepipeline").list_pipeline_executions(pipelineName=pipeline, maxResults=10)
        except Exception as e:
            log.warning("Không đọc được CodePipeline (%s)", _error_name(e))
            return
        if not getattr(self, "cp_connected", False):   # báo 1 lần để biết khoá và quyền đã đúng
            self.cp_connected = True
            recent = runs.get("pipelineExecutionSummaries", [])
            log.info("Đọc được CodePipeline: %d lần chạy gần đây, lần mới nhất %s", len(recent),
                     f"{recent[0].get('status')} lúc {_iso(recent[0].get('lastUpdateTime'))}" if recent else "chưa có")
        saved = []
        for run in reversed(runs.get("pipelineExecutionSummaries", [])):    # cũ trước, mới sau
            if run.get("status") != "Failed":
                continue
            key = f"{run['pipelineExecutionId']}:{_iso(run.get('lastUpdateTime'))}"   # bấm Retry rồi lỗi tiếp = lần mới
            if key in self.state["cp_seen"]:
                continue
            try:
                path = self.save_pipeline_failure(pipeline, run)
            except Exception as e:      # thiếu quyền, mạng...: vòng sau thử lại
                log.warning("Không kéo được log của lần chạy CodePipeline (%s)", _error_name(e))
                continue
            self.state["cp_seen"] = (self.state["cp_seen"] + [key])[-MAX_SEEN:]
            if path:
                saved.append(path)
        if saved:
            self.queue_ci_reports(saved)
            self.save()

    def save_pipeline_failure(self, pipeline, run):
        """Ghi <mã lần chạy>.log + .json. None nếu không tìm thấy action nào hỏng."""
        execution = run["pipelineExecutionId"]
        actions = self.aws("codepipeline").list_action_executions(
            pipelineName=pipeline, filter={"pipelineExecutionId": execution}).get("actionExecutionDetails", [])
        failed = next((a for a in actions if a.get("status") == "Failed"), None)
        if failed is None:
            return None
        provider = failed.get("input", {}).get("actionTypeId", {}).get("provider", "")
        result = failed.get("output", {}).get("executionResult", {})
        external = result.get("externalExecutionId", "")
        reasons = [r for r in (result.get("errorDetails", {}).get("message"), result.get("externalExecutionSummary")) if r]
        if provider == "CodeBuild" and external:
            step, text = self.codebuild_log(external, reasons)
        else:
            step = failed.get("actionName", "Deploy")
            text = self.deploy_log(provider, external, failed, reasons, run.get("startTime"), run.get("lastUpdateTime"))

        revision = (run.get("sourceRevisions") or [{}])[0].get("revisionId", "")
        branch = next((a.get("input", {}).get("configuration", {}).get("BranchName") for a in actions
                       if a.get("input", {}).get("configuration", {}).get("BranchName")), self.cfg["base"])
        region = self.cfg["cp_region"]
        meta = {"branch": branch, "commit": revision, "code_ref": revision if self.on_github(revision) else "",
                "job": f"CodePipeline {pipeline} · {failed.get('stageName', '?')}/{failed.get('actionName', '?')}",
                "failed_steps": [step], "completed_at": _iso(run.get("lastUpdateTime")),
                "url": f"https://{region}.console.aws.amazon.com/codesuite/codepipeline/pipelines/{pipeline}"
                       f"/executions/{execution}/timeline?region={region}"}
        folder = os.path.join(self.cfg["github"]["out_dir"], "codepipeline")
        os.makedirs(folder, exist_ok=True)
        base = os.path.join(folder, re.sub(r"[^A-Za-z0-9-]", "", execution)[:64])
        fetch_logs.write_file(base + ".json", json.dumps(meta, ensure_ascii=False))
        fetch_logs.write_file(base + ".log", ai.redact(text))
        return base + ".log"

    def on_github(self, sha):
        """Commit có trên GitHub thì AI đọc code đúng commit đó; chỉ có trên CodeCommit thì đọc nhánh chính."""
        if not re.fullmatch(r"[0-9a-f]{7,40}", sha or ""):
            return False
        try:
            self.gh.get(f"/commits/{sha}")
            return True
        except (urllib.error.URLError, OSError, ValueError, KeyError):
            return False

    def codebuild_log(self, build_id, reasons):
        build = self.aws("codebuild").batch_get_builds(ids=[build_id])["builds"][0]
        reasons = [c.get("message") for p in build.get("phases", []) if p.get("phaseStatus") not in (None, "SUCCEEDED")
                   for c in p.get("contexts", []) if c.get("message")] + reasons
        where = build.get("logs", {})
        lines = []
        if where.get("groupName") and where.get("streamName"):
            events = self.aws("logs").get_log_events(logGroupName=where["groupName"], logStreamName=where["streamName"],
                                                     startFromHead=False, limit=LOG_EVENTS)
            lines = "".join(e["message"] if e["message"].endswith("\n") else e["message"] + "\n"
                            for e in events.get("events", [])).splitlines()
        if not lines:
            reasons = reasons + ["Không có log trên CloudWatch (project CodeBuild đã bật CloudWatch logs chưa?)"]
        return build_log(lines, reasons)

    def deploy_log(self, provider, external, action, reasons, since, until):
        out = [*[f"##[error]{' '.join(r.split())[:280]}" for r in reasons[:3]], "##[error]Process completed with exit code 1.",
               "===== AWS: CodePipeline =====", *[_quote("message", r) for r in reasons]]
        config = action.get("input", {}).get("configuration", {})
        cluster, service = config.get("ClusterName"), config.get("ServiceName")
        if provider == "CodeDeployToECS" and external:
            try:
                deploy = self.aws("codedeploy")
                info = deploy.get_deployment(deploymentId=external)["deploymentInfo"]
                out += ["===== AWS: CodeDeploy =====", _quote("message", info.get("errorInformation", {}).get("message", ""))]
                for target in deploy.list_deployment_targets(deploymentId=external).get("targetIds", [])[:1]:
                    cluster, _, service = target.partition(":")
                    events = deploy.get_deployment_target(deploymentId=external, targetId=target)[
                        "deploymentTarget"].get("ecsTarget", {}).get("lifecycleEvents", [])
                    out += [_quote("message", f"{e.get('lifecycleEventName')}: {e['diagnostics']['message']}")
                            for e in events if e.get("diagnostics", {}).get("message")]
            except Exception as e:
                out.append(_quote("message", f"Không đọc được CodeDeploy: {_error_name(e)}"))
        if cluster and service:
            out += self.ecs_log(cluster, service, since, until)
        return "\n".join(out) + "\n"

    def ecs_log(self, cluster, service, since, until):
        out = []
        until = until and until + datetime.timedelta(minutes=10)   # chỉ lấy việc xảy ra trong lần chạy này
        try:
            ecs = self.aws("ecs")
            out.append("===== AWS: su kien cua ECS service =====")
            for svc in ecs.describe_services(cluster=cluster, services=[service]).get("services", []):
                for event in svc.get("events", [])[:15]:
                    created = event.get("createdAt")
                    if not (created and ((since and created < since) or (until and created > until))):
                        out.append(f"{_iso(created)} {event.get('message', '')}")
            out.append("===== AWS: task da dung =====")
            arns = ecs.list_tasks(cluster=cluster, desiredStatus="STOPPED").get("taskArns", [])[:20]
            for task in ecs.describe_tasks(cluster=cluster, tasks=arns).get("tasks", []) if arns else []:
                stopped = task.get("stoppedAt")
                if stopped and ((since and stopped < since) or (until and stopped > until)):
                    continue
                out.append(_quote("lyDo", task.get("stoppedReason", "")))
                for box in task.get("containers", []):
                    if box.get("exitCode") or box.get("reason"):
                        out.append(f'"container": {json.dumps(box.get("name"))}, "exitCode": {int(box.get("exitCode") or 0)}')
                        if box.get("reason"):
                            out.append(_quote("lyDo", box["reason"]))
        except Exception as e:
            out.append(_quote("message", f"Không đọc được ECS: {_error_name(e)}"))
        return out


def _error_name(error):
    """Mã lỗi AWS (AccessDeniedException...) hoặc tên ngoại lệ; không in nội dung (có thể chứa ARN, tài khoản)."""
    code = getattr(error, "response", {}) or {}
    return code.get("Error", {}).get("Code") or type(error).__name__
