"""CodePipeline: AWS GIẢ, không gọi mạng."""
import datetime
import json
import os
import tempfile
import unittest

from test_gate import gate  # noqa: F401  (đặt sys.path, tắt log)
import codepipeline
import logfilter
import views

NOW = datetime.datetime(2026, 1, 2, 3, 0, tzinfo=datetime.timezone.utc)
EARLIER = NOW - datetime.timedelta(minutes=10)
BUILD_LINES = [
    "[Container] 2026/01/02 02:50:00.1 Running command bash deploy/aws/build.sh", "== 1. Kiem tra ma nguon", "added 100 packages",
    "== 3. Chay thu image voi PostgreSQL tam", "  ĐẠT   /about", "  LỖI   /products   trả về 500",
    '[error] Error: Failed to lookup view "shop/produts" in views directory',
    "[Container] 2026/01/02 02:55:00.1 Command did not execute successfully bash deploy/aws/build.sh exit status 1",
    "[Container] 2026/01/02 02:55:00.2 Phase complete: BUILD State: FAILED",
]


class FakeAws:
    def __init__(self, provider, external):
        self.provider, self.external, self.calls = provider, external, []

    def __call__(self, name):
        return self

    def list_pipeline_executions(self, **kw):
        return {"pipelineExecutionSummaries": [
            {"pipelineExecutionId": "run-2", "status": "Failed", "startTime": EARLIER, "lastUpdateTime": NOW,
             "sourceRevisions": [{"revisionId": "a" * 40}]},
            {"pipelineExecutionId": "run-1", "status": "Succeeded", "lastUpdateTime": EARLIER}]}

    def list_action_executions(self, **kw):
        self.calls.append("actions")
        return {"actionExecutionDetails": [
            {"stageName": "Deploy", "actionName": "ECS", "status": "Failed",
             "input": {"actionTypeId": {"provider": self.provider}, "configuration": {}},
             "output": {"executionResult": {"externalExecutionId": self.external, "externalExecutionSummary": "action failed"}}},
            {"stageName": "Source", "status": "Succeeded", "input": {"configuration": {"BranchName": "main"}}}]}

    def batch_get_builds(self, ids):
        return {"builds": [{"logs": {"groupName": "g", "streamName": "s"}, "phases": []}]}

    def get_log_events(self, **kw):
        return {"events": [{"message": line + "\n"} for line in BUILD_LINES]}

    def get_deployment(self, deploymentId):
        return {"deploymentInfo": {"errorInformation": {"message": "The deployment failed because the task set is unhealthy"}}}

    def list_deployment_targets(self, deploymentId):
        return {"targetIds": ["ECS_AWS_lab:freshmart-bg-service"]}

    def get_deployment_target(self, **kw):
        return {"deploymentTarget": {"ecsTarget": {"lifecycleEvents": []}}}

    def describe_services(self, cluster, services):
        return {"services": [{"events": [
            {"createdAt": NOW, "message": "(service freshmart-bg-service) was unable to place a task: no memory"},
            {"createdAt": EARLIER - datetime.timedelta(days=1), "message": "(service x) has failed hôm qua"},
            {"createdAt": NOW + datetime.timedelta(days=2), "message": "(service x) has failed hôm sau"}]}]}

    def list_tasks(self, **kw):
        return {"taskArns": ["t1"]}

    def describe_tasks(self, **kw):
        return {"tasks": [{"stoppedAt": NOW, "stoppedReason": "Essential container in task exited",
                           "containers": [{"name": "app", "exitCode": 1}]}]}


class Pipeline(codepipeline.CodePipelineMixin):
    def __init__(self, folder, aws):
        self.cfg = {"codepipeline": "freshmart-pipeline", "cp_region": "ap-southeast-1", "base": "main",
                    "github": {"out_dir": folder}}
        self.state, self.aws_clients, self.queued = {"cp_seen": []}, aws, []
        self.gh = type("G", (), {"get": lambda s, path: {}})()

    def queue_ci_reports(self, saved):
        self.queued += saved

    def save(self):
        pass


class CodePipelineTest(unittest.TestCase):
    def run_once(self, provider, external):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = Pipeline(tmp.name, FakeAws(provider, external))
        p.pull_pipeline_logs()
        self.assertEqual(len(p.queued), 1)
        with open(p.queued[0], encoding="utf-8") as f:
            text = f.read()
        with open(p.queued[0][:-4] + ".json", encoding="utf-8") as f:
            meta = json.load(f)
        return p, meta, logfilter.analyze(text, meta)

    def test_build_failure_shows_the_app_error_first(self):
        _, meta, found = self.run_once("CodeBuild", "proj:123")
        self.assertEqual((found["step"], found["group"]), ("3. Chay thu image voi PostgreSQL tam", "tests"))
        self.assertIn('Failed to lookup view "shop/produts"', found["excerpt"].splitlines()[1])
        self.assertNotIn("ĐẠT", found["excerpt"])
        self.assertNotIn("cd", found)
        message = views.ci_failure({"repo": "me/shop", "ai": "bedrock"}, meta, found)
        self.assertIn("console.aws.amazon.com", message)
        self.assertIn("Xem trên AWS", message)

    def test_deploy_failure_reports_the_aws_reason(self):
        _, meta, found = self.run_once("CodeDeployToECS", "d-ABC")
        self.assertTrue(found["cd"])
        self.assertIn("task set is unhealthy", found["excerpt"])
        self.assertIn("unable to place a task", found["excerpt"])
        self.assertNotIn("hôm qua", found["excerpt"])
        self.assertNotIn("hôm sau", found["excerpt"])
        self.assertEqual((meta["branch"], meta["code_ref"]), ("main", "a" * 40))

    def test_same_failure_is_reported_once(self):
        p, _, _ = self.run_once("CodeDeployToECS", "d-ABC")
        p.pull_pipeline_logs()
        self.assertEqual((len(p.queued), p.aws_clients.calls), (1, ["actions"]))

    def test_aws_error_is_retried_later(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        aws = FakeAws("CodeBuild", "proj:1")
        aws.batch_get_builds = lambda ids: (_ for _ in ()).throw(RuntimeError("AccessDenied"))
        p = Pipeline(tmp.name, aws)
        p.pull_pipeline_logs()
        self.assertEqual((p.queued, p.state["cp_seen"]), ([], []))


if __name__ == "__main__":
    unittest.main()
