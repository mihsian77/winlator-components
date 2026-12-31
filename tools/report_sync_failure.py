#!/usr/bin/env python3
"""When a scheduled component sync fails, open or update one tracking issue.

The workflow keeps running after a failed sync so it can still refresh the
local index and push it. This script makes that failure visible outside the
Actions page. It never prints the token.
"""
import argparse
import json
import os
import sys
import urllib.request

TITLE_PREFIX = "[自动同步失败] "


def api_request(url, token, method="GET", payload=None):
    data = None
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"token {token}"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def find_open_issue(repo, title, token):
    page = 1
    while True:
        url = (f"https://api.github.com/repos/{repo}/issues"
               f"?state=open&per_page=100&page={page}")
        issues = api_request(url, token)
        for issue in issues:
            if "pull_request" in issue:
                continue
            if issue.get("title") == title:
                return issue
        if len(issues) < 100:
            return None
        page += 1


def report_failure(repo, workflow, run_url, details, token):
    title = TITLE_PREFIX + workflow
    body = (
        f"运行链接：{run_url}\n\n"
        f"步骤结果：{details}\n\n"
        "本轮同步没有全部成功；如果索引刷新和仓库校验通过，对应提交仍会推送。"
        "修复后请手动关闭本 issue。"
    )
    issue = find_open_issue(repo, title, token)
    if issue:
        api_request(
            f"https://api.github.com/repos/{repo}/issues/{issue['number']}/comments",
            token, method="POST", payload={"body": body})
        print(f"已在 issue #{issue['number']} 追加失败记录")
        return issue["number"]
    created = api_request(
        f"https://api.github.com/repos/{repo}/issues",
        token, method="POST", payload={"title": title, "body": body})
    print(f"已创建 issue #{created['number']}")
    return created["number"]


def main():
    ap = argparse.ArgumentParser(description="同步失败时创建/更新跟踪 issue")
    ap.add_argument("--repo", default="mihsian77/winlator-components")
    ap.add_argument("--workflow", required=True)
    ap.add_argument("--run-url", required=True)
    ap.add_argument("--details", default="")
    args = ap.parse_args()
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not token:
        print("FAIL 缺少 GH_TOKEN/GITHUB_TOKEN，无法写失败 issue", file=sys.stderr)
        return 1
    try:
        report_failure(args.repo, args.workflow, args.run_url,
                       args.details or "未知", token)
    except Exception as e:
        print(f"FAIL 上报同步失败时出错: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
