#!/usr/bin/env python3
"""采集个人主页所需的全部 GitHub 数据（GraphQL + REST），带重试与降级。

输出一份纯 JSON，供 scene / cards / stats_page 三个渲染器共用。
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
TZ_NAME = "UTC+8"
USER = os.environ.get("STATS_USER", "xunyyds").strip() or "xunyyds"
TOKEN = (os.environ.get("STATS_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()

# GitHub 官方语言色板，缺失时按顺序兜底
LANG_COLORS = {
    "JavaScript": "#f1e05a",
    "TypeScript": "#3178c6",
    "Python": "#3572A5",
    "Java": "#b07219",
    "Kotlin": "#A97BFF",
    "HTML": "#e34c26",
    "CSS": "#563d7c",
    "Shell": "#89e051",
    "C": "#555555",
    "C++": "#f34b7d",
    "C#": "#178600",
    "Rust": "#dea584",
    "Go": "#00ADD8",
    "Swift": "#F05138",
    "Dart": "#00B4AB",
    "Ruby": "#701516",
    "PHP": "#4F5D95",
    "Vue": "#41b883",
    "SCSS": "#c6538c",
    "Batchfile": "#C1F12E",
    "PowerShell": "#012456",
    "CMake": "#DA3434",
    "AIDL": "#34b7f1",
    "Jupyter Notebook": "#DA5B0B",
    "Objective-C": "#438eff",
    "Assembly": "#6E4C13",
    "Makefile": "#427819",
    "Dockerfile": "#384d54",
    "Groovy": "#4298b8",
    "Lua": "#000080",
    "Perl": "#0298c3",
    "R": "#198CE7",
    "Scala": "#c22d40",
    "Solidity": "#AA6746",
    "Svelte": "#ff3e00",
    "TeX": "#3D6117",
    "Zig": "#ec915c",
}

FALLBACK_COLORS = [
    "#5b8bd0", "#d08770", "#a3be8c", "#b48ead", "#ebcb8b",
    "#88c0d0", "#bf616a", "#8fbcbb", "#d8a657", "#7aa2f7",
]


def log(message):
    print(message, file=sys.stderr)


def request(url, token, payload=None, accept="application/vnd.github+json", attempts=4):
    """发一个请求，5xx / 超时重试，返回 (status, body)。"""
    data = None
    headers = {
        "Accept": accept,
        "User-Agent": USER + "-profile-stats",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token

    last = None
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                raw = resp.read()
                # 202 是"正在算"，body 可能是空的：返回 None 让调用方决定要不要重试
                if not raw.strip():
                    return resp.status, None
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as exc:
            last = exc
            body = b""
            try:
                body = exc.read()
            except Exception:  # noqa: BLE001 - 读取失败不影响重试
                pass
            if exc.code in (401, 404, 422):
                raise RuntimeError("GitHub 拒绝请求 %s：%s %s" % (url, exc.code, body[:200]))
            time.sleep(2 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("GitHub 请求失败 %s：%s" % (url, last))


def rest(path, params=None, token=TOKEN):
    url = "https://api.github.com" + path
    if params:
        url += "?" + urllib.parse.urlencode(params, safe=":")
    _, body = request(url, token)
    return body


def graphql(query, token=TOKEN):
    _, body = request("https://api.github.com/graphql", token, payload={"query": query})
    if body.get("errors"):
        raise RuntimeError("GraphQL 错误：" + json.dumps(body["errors"], ensure_ascii=False)[:400])
    return body["data"]


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%S+08:00")


def window_totals(since, now_label):
    """某个时间窗内的贡献总量（提交 / PR / Issue / 评审）。"""
    query = (
        'query{ user(login:"%s"){ contributionsCollection(from:"%s", to:"%s"){'
        " totalCommitContributions totalPullRequestContributions"
        " totalIssueContributions totalPullRequestReviewContributions"
        " restrictedContributionsCount } } }"
    ) % (USER, iso(since), iso(now_label))
    return graphql(query)["user"]["contributionsCollection"]


def fetch_profile_and_calendar():
    query = (
        'query{ user(login:"%s"){ login name bio location createdAt'
        " followers{totalCount} following{totalCount}"
        " repositories(privacy:PUBLIC){totalCount}"
        " contributionsCollection{ contributionCalendar{ totalContributions"
        " weeks{ contributionDays{ date contributionCount } } } } } }"
    ) % USER
    user = graphql(query)["user"]
    calendar = user["contributionsCollection"]["contributionCalendar"]
    weeks = []
    for week in calendar["weeks"]:
        weeks.append(
            [
                {"date": day["date"], "count": int(day["contributionCount"])}
                for day in week["contributionDays"]
            ]
        )
    # GraphQL 的 privacy 过滤在本人视角下会失效（会把私有仓库也算进来），
    # 公开仓库数以 profiles 接口为准。
    try:
        profile = rest("/users/" + USER)
        user["publicReposAccurate"] = int(profile.get("public_repos") or 0)
        # gists 在 GraphQL 里对 GITHUB_TOKEN 会报 "Resource not accessible by integration"，
        # 走 REST 资料接口的 public_gists 更稳。
        user["gistsAccurate"] = int(profile.get("public_gists") or 0)
    except RuntimeError as exc:
        log("用户资料接口失败，公开仓库数退回 GraphQL：" + str(exc))
    return user, weeks


def fetch_search_counts(now):
    """REST 搜索：总量、合并 PR、已关闭 Issue 等搜索接口独有的数字。"""
    def count(query):
        last = None
        for attempt in range(3):
            try:
                body = rest("/search/issues", {"q": query, "per_page": 1})
                return int(body["total_count"])
            except RuntimeError as exc:
                last = exc
                if "422" in str(exc) or "401" in str(exc) or "403" in str(exc):
                    raise
                time.sleep(3 * (attempt + 1))
        raise RuntimeError("搜索接口失败：" + str(last))

    def commits(query):
        last = None
        for attempt in range(3):
            try:
                body = rest("/search/commits", {"q": query, "per_page": 1})
                return int(body["total_count"])
            except RuntimeError as exc:
                last = exc
                time.sleep(3 * (attempt + 1))
        raise RuntimeError("提交搜索失败：" + str(last))

    since_day = iso(now.replace(hour=0, minute=0, second=0, microsecond=0))
    out = {}
    # 搜索接口是补充口径：限流/失败时逐项跳过，不让整个构建挂掉。
    queries = (
        ("commits_total", commits, "author:%s" % USER),
        ("commits_today", commits, "author:%s committer-date:>=%s" % (USER, since_day)),
        ("prs_total", count, "author:%s type:pr" % USER),
        ("prs_open", count, "author:%s type:pr is:open" % USER),
        ("prs_merged", count, "author:%s type:pr is:merged" % USER),
        ("issues_total", count, "author:%s type:issue" % USER),
        ("issues_open", count, "author:%s type:issue is:open" % USER),
        ("issues_closed", count, "author:%s type:issue is:closed" % USER),
        ("reviews_total", count, "reviewed-by:%s type:pr" % USER),
    )
    for key, fn, query in queries:
        try:
            out[key] = fn(query)
        except RuntimeError as exc:
            log("搜索统计 %s 不可用，本次跳过：%s" % (key, exc))
    return out


def fetch_repos():
    repos = []
    page = 1
    while page <= 5:
        batch = rest(
            "/users/" + USER + "/repos",
            {"per_page": 100, "page": page, "type": "owner", "sort": "pushed"},
        )
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return repos


def fetch_languages(repos):
    """每个仓库的语言字节数，失败则用主语言占位。"""
    per_repo = {}
    for repo in repos:
        name = repo["name"]
        try:
            langs = rest("/repos/" + USER + "/" + name + "/languages")
        except RuntimeError as exc:
            log("语言查询失败 %s：%s" % (name, exc))
            langs = {}
        if not langs and repo.get("language"):
            langs = {repo["language"]: max(int(repo.get("size") or 1), 1) * 1024}
        per_repo[name] = langs
    return per_repo


def fetch_repo_stats(repos, attempt_delay=2.0, attempts=4):
    """新增/删除行数与提交数（/stats/contributors 是异步计算的，需要轮询）。"""
    totals = {"additions": 0, "deletions": 0, "commits": 0}
    per_repo = {}
    missing = []
    for repo in repos:
        name = repo["name"]
        data = None
        for attempt in range(attempts):
            try:
                status, body = request(
                    "https://api.github.com/repos/%s/%s/stats/contributors" % (USER, name),
                    TOKEN,
                )
            except RuntimeError as exc:
                log("仓库统计失败 %s：%s" % (name, exc))
                break
            if status == 200 and body:
                data = body
                break
            time.sleep(attempt_delay * (attempt + 1))
        if not data:
            missing.append(name)
            continue
        row = {"additions": 0, "deletions": 0, "commits": 0}
        for contributor in data:
            author = (contributor.get("author") or {}).get("login", "")
            if author.lower() != USER.lower():
                continue
            for week in contributor.get("weeks", []):
                row["additions"] += int(week.get("a") or 0)
                row["deletions"] += int(week.get("d") or 0)
                row["commits"] += int(week.get("c") or 0)
        per_repo[name] = row
        for key in totals:
            totals[key] += row[key]
    if missing:
        log("以下仓库统计暂不可用：" + ", ".join(missing))
    return totals, per_repo, missing


def streaks(days):
    """连续贡献天数、最长连续、最佳单日、活跃天数。"""
    ordered = sorted(days, key=lambda d: d["date"])
    current = 0
    longest = 0
    run = 0
    best_day = None
    active = 0
    for day in ordered:
        if day["count"] > 0:
            active += 1
            run += 1
            if best_day is None or day["count"] > best_day["count"]:
                best_day = day
        else:
            longest = max(longest, run)
            run = 0
    longest = max(longest, run)

    # 当前连续：从最后一天往前数，允许今天是 0（还没开始写）
    tail = list(reversed(ordered))
    if tail and tail[0]["count"] == 0:
        tail = tail[1:]
    for day in tail:
        if day["count"] > 0:
            current += 1
        else:
            break

    weekday = [0] * 7
    for day in ordered:
        moment = datetime.strptime(day["date"], "%Y-%m-%d")
        weekday[moment.weekday()] += day["count"]
    peak_weekday = max(range(7), key=lambda i: weekday[i]) if ordered else 0
    return {
        "current": current,
        "longest": longest,
        "active_days": active,
        "total_days": len(ordered),
        "best_day": best_day,
        "peak_weekday": peak_weekday,
        "peak_weekday_total": weekday[peak_weekday],
        "weekday": weekday,
    }


def sort_languages(per_repo):
    bytes_by_lang = {}
    repos_by_lang = {}
    for repo, langs in per_repo.items():
        for lang, size in langs.items():
            bytes_by_lang[lang] = bytes_by_lang.get(lang, 0) + int(size)
            repos_by_lang[lang] = repos_by_lang.get(lang, 0) + 1
    total = sum(bytes_by_lang.values()) or 1
    ordered = sorted(bytes_by_lang.items(), key=lambda kv: kv[1], reverse=True)
    out = []
    for index, (lang, size) in enumerate(ordered):
        out.append(
            {
                "name": lang,
                "bytes": size,
                "percent": round(size * 100.0 / total, 2),
                "repos": repos_by_lang[lang],
                "color": LANG_COLORS.get(lang) or FALLBACK_COLORS[index % len(FALLBACK_COLORS)],
            }
        )
    return out, total


def collect(with_repo_stats=True):
    now = datetime.now(TZ)
    user, weeks = fetch_profile_and_calendar()
    days = [day for week in weeks for day in week]

    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = midnight - timedelta(days=midnight.weekday())
    month_start = midnight.replace(day=1)
    year_start = midnight.replace(month=1, day=1)

    windows = {
        "today": window_totals(midnight, now),
        "week": window_totals(week_start, now),
        "month": window_totals(month_start, now),
        "year": window_totals(year_start, now),
    }

    repos = fetch_repos()
    languages_per_repo = fetch_languages(repos)
    languages, language_bytes = sort_languages(languages_per_repo)

    git_totals, git_per_repo, missing = (
        fetch_repo_stats(repos) if with_repo_stats else ({"additions": 0, "deletions": 0, "commits": 0}, {}, [])
    )
    search = fetch_search_counts(now)

    repo_rows = []
    for repo in repos:
        repo_rows.append(
            {
                "name": repo["name"],
                "url": repo["html_url"],
                "stars": int(repo.get("stargazers_count") or 0),
                "forks": int(repo.get("forks_count") or 0),
                "watchers": int(repo.get("watchers_count") or 0),
                "issues": int(repo.get("open_issues_count") or 0),
                "size": int(repo.get("size") or 0),
                "language": repo.get("language") or "",
                "fork": bool(repo.get("fork")),
                "archived": bool(repo.get("archived")),
                "pushed_at": repo.get("pushed_at") or "",
                "created_at": repo.get("created_at") or "",
                "description": repo.get("description") or "",
                "topics": repo.get("topics") or [],
            }
        )
    repo_rows.sort(key=lambda r: (-r["stars"], r["name"]))

    git_rows = []
    for row in repo_rows:
        stat = git_per_repo.get(row["name"]) or {}
        git_rows.append(
            {
                "name": row["name"],
                "commits": stat.get("commits", 0),
                "additions": stat.get("additions", 0),
                "deletions": stat.get("deletions", 0),
            }
        )

    data = {
        "generated_at": now.strftime("%Y-%m-%d %H:%M"),
        "generated_iso": now.isoformat(),
        "timezone": TZ_NAME,
        "user": {
            "login": user.get("login") or USER,
            "name": user.get("name") or "",
            "bio": user.get("bio") or "",
            "location": user.get("location") or "",
            "created_at": user.get("createdAt") or "",
            "followers": int((user.get("followers") or {}).get("totalCount") or 0),
            "following": int((user.get("following") or {}).get("totalCount") or 0),
            "gists": int(
                user.get("gistsAccurate") or (user.get("gists") or {}).get("totalCount") or 0
            ),
            "public_repos": int(
                user.get("publicReposAccurate")
                or (user.get("repositories") or {}).get("totalCount")
                or 0
            ),
        },
        "calendar": {"total": int(sum(day["count"] for day in days)), "weeks": weeks},
        "streaks": streaks(days),
        "windows": windows,
        "search": search,
        "repos": repo_rows,
        "languages": languages,
        "language_bytes": language_bytes,
        "git": {
            "totals": git_totals,
            "repos": git_rows,
            "missing": missing,
        },
        "totals": {
            "stars": sum(row["stars"] for row in repo_rows),
            "forks": sum(row["forks"] for row in repo_rows),
            "watchers": sum(row["watchers"] for row in repo_rows),
            "open_issues": sum(row["issues"] for row in repo_rows),
            "repo_size_kb": sum(row["size"] for row in repo_rows),
            "forked_repos": sum(1 for row in repo_rows if row["fork"]),
        },
    }
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description="采集 GitHub 统计数据")
    parser.add_argument("--out", default="build/data.json")
    parser.add_argument("--no-repo-stats", action="store_true", help="跳过逐仓库的新增/删除行统计")
    parser.add_argument("--reuse", help="复用已有 data.json（只补齐缺失字段，用于本地预览）")
    args = parser.parse_args(argv)

    if args.reuse:
        with open(args.reuse, encoding="utf-8") as fh:
            data = json.load(fh)
        log("复用 " + args.reuse)
    else:
        data = collect(with_repo_stats=not args.no_repo_stats)

    out_dir = os.path.dirname(args.out)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    log("wrote " + args.out)
    print(json.dumps({"languages": len(data["languages"]), "repos": len(data["repos"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
