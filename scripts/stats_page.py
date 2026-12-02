#!/usr/bin/env python3
"""生成仓库根目录的完整统计页 `stats.md`（Markdown 文档，不是 HTML）。

用法：
    python scripts/stats_page.py --data build/data.json --out stats.md

页面结构：概览 → 贡献 → 连续记录 → 贡献分布 → 仓库 → 代码改动 → 语言 → 说明。
所有数字都来自 `build/data.json`，不做联网请求。
"""

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone

# 运行时 scripts/ 在 sys.path 里，这里再兜底一次，保证直接执行本文件也能 import
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import theme  # noqa: E402

TZ = timezone(timedelta(hours=8))
TZ_NAME = "UTC+8"
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
WINDOWS = [("today", "今日"), ("week", "本周"), ("month", "本月"), ("year", "近一年")]
DASH = "--"
BAR_UNITS = 24
LEFT = ":---"
RIGHT = "---:"


# ---------------------------------------------------------------- 格式化小工具


def _num(value):
    """千分位整数；缺值写 --。"""
    if value is None:
        return DASH
    try:
        return theme.fmt_int(value)
    except (TypeError, ValueError):
        return DASH


def _pct(value, digits=2):
    """百分比；缺值写 --。"""
    if value is None:
        return DASH
    return ("%." + str(digits) + "f%%") % float(value)


def _kb_size(kb):
    """KB 转可读体积（仓库体积字段的单位是 KB）。"""
    if kb is None:
        return DASH
    return theme.fmt_bytes(float(kb) * 1024.0)


def _byte_size(value):
    """字节数转可读体积。"""
    if value is None:
        return DASH
    return theme.fmt_bytes(float(value))


def _date(value):
    """ISO 时间折算到 UTC+8 的 YYYY-MM-DD；解析失败时退回原始前 10 位。"""
    if not value:
        return DASH
    text = str(value).strip()
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text[:10] or DASH
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(TZ).strftime("%Y-%m-%d")


def _cell(value):
    """表格单元格文本：压平换行、转义竖线，空值写 --。"""
    text = "" if value is None else str(value)
    text = text.replace("\r", " ").replace("\n", " ").strip()
    text = text.replace("|", "\\|")
    return text or DASH


def _bar(value, peak):
    """用 █ 画一条定长比例条，尾巴用 · 补齐，方便对齐。"""
    if value is None or not peak:
        return DASH
    units = int(round(float(value) / float(peak) * BAR_UNITS))
    if value > 0 and units < 1:
        units = 1
    units = max(0, min(BAR_UNITS, units))
    return "`" + "█" * units + "·" * (BAR_UNITS - units) + "`"


def _table(headers, rows, aligns):
    """拼一个带对齐行的 Markdown 表格。"""
    out = ["| " + " | ".join(headers) + " |"]
    out.append("| " + " | ".join(aligns) + " |")
    for row in rows:
        out.append("| " + " | ".join(row) + " |")
    return out


def _kv_table(pairs):
    """两列「指标 / 数值」表。"""
    return _table(["指标", "数值"], [[_cell(k), _cell(v)] for k, v in pairs], [LEFT, RIGHT])


def _signed(value):
    """带正负号的千分位整数（净增行用）；缺值写 --。"""
    if value is None:
        return DASH
    number = int(value)
    return ("+" if number >= 0 else "-") + "{:,}".format(abs(number))


def _sum(values):
    """把可能为 None 的数字加起来，保留原始数值类型（整数仍是整数、小数仍是小数）；
    一个可用值都没有时返回 None。"""
    total = None
    for value in values:
        if value is None:
            continue
        total = value if total is None else total + value
    return total


# ---------------------------------------------------------------- 各章节


def _section_header(data):
    """标题 + 一句话说明 + 更新时间 + 时区。"""
    user = data.get("user") or {}
    login = user.get("login") or "GitHub 用户"
    name = user.get("name") or login
    generated = data.get("generated_at") or DASH
    zone = data.get("timezone") or TZ_NAME

    lines = ["# %s 的 GitHub 统计" % login, ""]
    lines.append(
        "%s（@%s）的公开数据完整快照：贡献、连续记录、分布、仓库、语言与代码改动。" % (name, login)
    )
    lines.append("")
    lines.append("- **更新时间**：%s" % generated)
    lines.append("- **统计时区**：%s（北京时间，贡献窗口按此时区切分）" % zone)
    lines.append("- **更新频率**：每小时整点自动重写本页")
    if user.get("bio"):
        lines.append("- **简介**：%s" % _cell(user.get("bio")))
    lines.append("")
    return lines


def _section_overview(data):
    """概览：账号、社区、体量三组数字合并成一张表。"""
    user = data.get("user") or {}
    totals = data.get("totals") or {}
    languages = data.get("languages") or []

    # 注意：GitHub 的 watchers_count 与 stargazers_count 是同一个数，故不单列「总 Watcher」
    pairs = [
        ("关注者 Followers", _num(user.get("followers"))),
        ("关注中 Following", _num(user.get("following"))),
        ("公开仓库 Public repos", _num(user.get("public_repos"))),
        ("Gist", _num(user.get("gists"))),
        ("账号创建", _date(user.get("created_at"))),
        ("总 Star", _num(totals.get("stars"))),
        ("总 Fork", _num(totals.get("forks"))),
        ("仓库总体积", _kb_size(totals.get("repo_size_kb"))),
        ("我名下仓库里未关闭的 Issue", _num(totals.get("open_issues"))),
        ("Fork 来的仓库", _num(totals.get("forked_repos"))),
        ("统计到的语言", ("%d 种" % len(languages)) if languages else DASH),
    ]
    return ["## 概览", ""] + _kv_table(pairs) + [""]


def _section_contributions(data):
    """贡献表：GraphQL 四个时间窗；另附搜索通道（另一套口径）的统计。"""
    windows = data.get("windows") or {}
    search = data.get("search") or {}

    headers = ["指标"] + [label for _, label in WINDOWS]
    aligns = [LEFT] + [RIGHT] * len(WINDOWS)
    lookup = {
        "提交": "totalCommitContributions",
        "PR": "totalPullRequestContributions",
        "Issue": "totalIssueContributions",
        "评审": "totalPullRequestReviewContributions",
    }

    rows = []
    for label, window_key in lookup.items():
        row = [label]
        for name, _ in WINDOWS:
            bucket = windows.get(name) or {}
            row.append(_num(bucket.get(window_key)))
        rows.append(row)

    lines = ["## 贡献", ""]
    lines += _table(headers, rows, aligns)
    lines.append("")
    lines.append(
        "四列都来自 GitHub GraphQL 贡献统计，按 UTC+8 切窗；周跨月时「本周」与「本月」"
        "有重叠日期，两列不能相加。另一套口径的搜索数字见下。"
    )
    lines.append("")

    closed_issues = search.get("issues_closed")
    open_issues = search.get("issues_open")
    issue_title = "我创建的 Issue"
    if open_issues is not None or closed_issues is not None:
        issue_title = "我创建的 Issue（仍开启 %s / 已关闭 %s）" % (
            _num(open_issues),
            _num(closed_issues),
        )

    details = [
        ("搜索到的提交", search.get("commits_total")),
        ("搜索到的今日提交", search.get("commits_today")),
        ("搜索到的 PR", search.get("prs_total")),
        ("其中已合并", search.get("prs_merged")),
        ("其中仍开启", search.get("prs_open")),
        (issue_title, search.get("issues_total")),
        ("搜索到的评审", search.get("reviews_total")),
    ]
    known = [(k, _num(v)) for k, v in details if v is not None]
    if known:
        lines.append("### 搜索通道统计（另一套口径）")
        lines.append("")
        lines += _kv_table(known)
        lines.append("")
        lines.append(
            "搜索接口按作者匹配，只覆盖能被搜索到的公开仓库与其分支，因此这里的数字与上面的贡献窗口"
            "对不上（提交 %s 对 %s），偏低是正常现象；两者是两套口径，不能相加，也不能互相换算。"
            % (_num(search.get("commits_total")), _num(((windows.get("year") or {}).get("totalCommitContributions"))))
        )
        lines.append("")
    return lines


def _section_streaks(data):
    """连续记录：连续天数、活跃天数、最佳单日、最活跃星期。"""
    streaks = data.get("streaks") or {}
    best_day = streaks.get("best_day") or {}
    peak_index = streaks.get("peak_weekday")
    peak_label = DASH
    if isinstance(peak_index, int) and 0 <= peak_index < len(WEEKDAYS):
        peak_label = WEEKDAYS[peak_index]

    current = streaks.get("current")
    longest = streaks.get("longest")
    active = streaks.get("active_days")
    total_days = streaks.get("total_days")
    ratio = None
    if active is not None and total_days:
        ratio = float(active) / float(total_days) * 100.0

    best_text = DASH
    if best_day.get("date") or best_day.get("count") is not None:
        best_text = "%s（%s 次）" % (_date(best_day.get("date")), _num(best_day.get("count")))

    pairs = [
        ("当前连续", ("%s 天" % _num(current)) if current is not None else DASH),
        ("最长连续", ("%s 天" % _num(longest)) if longest is not None else DASH),
        ("活跃天数", ("%s 天" % _num(active)) if active is not None else DASH),
        ("统计天数", ("%s 天" % _num(total_days)) if total_days is not None else DASH),
        ("活跃占比", _pct(ratio)),
        ("最佳单日", best_text),
        ("最活跃星期", peak_label if peak_index is not None else DASH),
        ("最活跃星期合计", _num(streaks.get("peak_weekday_total"))),
        ("近一年日历贡献合计", _num((data.get("calendar") or {}).get("total"))),
    ]
    return ["## 连续记录", ""] + _kv_table(pairs) + [""]


def _month_buckets(calendar):
    """把贡献日历按月份聚合，返回 [(YYYY-MM, 次数)]，按时间升序。"""
    buckets = {}
    for week in calendar.get("weeks") or []:
        for day in week or []:
            date = (day or {}).get("date")
            if not date:
                continue
            key = str(date)[:7]
            buckets[key] = buckets.get(key, 0) + int(day.get("count") or 0)
    return sorted(buckets.items())


def _section_distribution(data):
    """贡献分布：按星期七个数给一行比例条，再按月给一份明细。"""
    streaks = data.get("streaks") or {}
    weekday_counts = [int(v or 0) for v in (streaks.get("weekday") or [])]
    lines = ["## 贡献分布", ""]

    if len(weekday_counts) == 7 and sum(weekday_counts) > 0:
        peak = max(weekday_counts)
        week_total = sum(weekday_counts)
        rows = []
        for index, count in enumerate(weekday_counts):
            rows.append(
                [
                    WEEKDAYS[index],
                    _num(count),
                    _pct(float(count) / week_total * 100.0),
                    _bar(count, peak),
                ]
            )
        lines.append("### 按星期")
        lines.append("")
        lines += _table(["星期", "贡献", "占比", "分布"], rows, [LEFT, RIGHT, RIGHT, LEFT])
        lines.append("")
        lines.append("合计 %s 次贡献；比例条以最高的一天（%s 次）为满格。" % (_num(week_total), _num(peak)))
        lines.append("")
    else:
        lines.append("本次没有取到按星期的贡献分布。")
        lines.append("")

    months = _month_buckets(data.get("calendar") or {})
    if months:
        peak = max(count for _, count in months)
        rows = []
        for key, count in months:
            rows.append([key, _num(count), _bar(count, peak)])
        lines.append("### 按月")
        lines.append("")
        lines += _table(["月份", "贡献", "分布"], rows, [LEFT, RIGHT, LEFT])
        lines.append("")
        lines.append("合计 %s 次贡献（近一年日历口径）。" % _num(_sum(count for _, count in months)))
        lines.append("")
        lines.append("按月来自贡献日历的原始分桶，首末两月只覆盖部分日期，数字偏小属正常。")
        lines.append("")
    return lines


def _section_repos(data):
    """仓库表：按 Star 降序，Fork 与归档在名称后标注。"""
    repos = list(data.get("repos") or [])
    lines = ["## 仓库", ""]
    if not repos:
        lines.append("本次没有取到仓库数据，相关指标留空。")
        lines.append("")
        return lines

    repos.sort(key=lambda repo: (-(repo.get("stars") or 0), -(repo.get("forks") or 0), repo.get("name") or ""))

    rows = []
    for repo in repos:
        name = repo.get("name") or DASH
        url = repo.get("url")
        label = "[%s](%s)" % (_cell(name), url) if url else _cell(name)
        marks = []
        if repo.get("fork"):
            marks.append("Fork")
        if repo.get("archived"):
            marks.append("已归档")
        if marks:
            label += "（%s）" % "、".join(marks)
        rows.append(
            [
                label,
                _num(repo.get("stars")),
                _num(repo.get("forks")),
                _cell(repo.get("language")),
                _kb_size(repo.get("size")),
                _date(repo.get("pushed_at")),
                _cell(repo.get("description")),
            ]
        )

    total_stars = _sum(repo.get("stars") for repo in repos)
    total_forks = _sum(repo.get("forks") for repo in repos)
    total_size = _sum(repo.get("size") for repo in repos)
    forked = len([repo for repo in repos if repo.get("fork")])
    rows.append(
        [
            "**合计**",
            "**%s**" % _num(total_stars),
            "**%s**" % _num(total_forks),
            DASH,
            "**%s**" % _kb_size(total_size),
            DASH,
            "共 %d 个仓库，其中 Fork %d 个" % (len(repos), forked),
        ]
    )

    lines += _table(
        ["仓库", "Star", "Fork", "语言", "体积", "最后推送", "描述"],
        rows,
        [LEFT, RIGHT, RIGHT, LEFT, RIGHT, LEFT, LEFT],
    )
    lines.append("")
    lines.append("按 Star 降序；只统计公开仓库，私有仓库不计入；最后推送时间已折算到 UTC+8。")
    lines.append("")
    return lines


def _section_git(data):
    """本人名下仓库的代码改动：总计 + 逐仓库新增删除 + 缺失仓库提示。"""
    git = data.get("git") or {}
    totals = git.get("totals") or {}
    repos = list(git.get("repos") or [])
    missing = [str(name) for name in (git.get("missing") or []) if str(name).strip()]
    lines = ["## 本人名下仓库的代码改动（按作者匹配）", ""]

    additions = totals.get("additions")
    deletions = totals.get("deletions")
    net = None
    if additions is not None or deletions is not None:
        net = int(additions or 0) - int(deletions or 0)

    pairs = [
        ("新增行", _num(additions)),
        ("删除行", _num(deletions)),
        ("净增行", _signed(net)),
        ("提交数", _num(totals.get("commits"))),
    ]
    lines += _kv_table(pairs)
    lines.append("")
    if repos:
        lines.append(
            "这一节按作者匹配，只统计本人名下 %d 个公开仓库，是贡献统计的一个子集；"
            "所以提交数（%s）小于「近一年」列的 %s 次是口径不同，不是统计错误。"
            % (
                len(repos),
                _num(totals.get("commits")),
                _num(((data.get("windows") or {}).get("year") or {}).get("totalCommitContributions")),
            )
        )
        lines.append("")

    if repos:
        repos.sort(key=lambda item: (-(item.get("additions") or 0), item.get("name") or ""))
        rows = []
        for repo in repos:
            repo_add = repo.get("additions")
            repo_del = repo.get("deletions")
            repo_net = None
            if repo_add is not None or repo_del is not None:
                repo_net = int(repo_add or 0) - int(repo_del or 0)
            rows.append(
                [
                    _cell(repo.get("name")),
                    _num(repo.get("commits")),
                    _num(repo_add),
                    _num(repo_del),
                    _signed(repo_net),
                ]
            )
        rows.append(
            [
                "**合计**",
                "**%s**" % _num(_sum(repo.get("commits") for repo in repos)),
                "**%s**" % _num(_sum(repo.get("additions") for repo in repos)),
                "**%s**" % _num(_sum(repo.get("deletions") for repo in repos)),
                "**%s**" % _signed(net),
            ]
        )
        lines += _table(["仓库", "提交", "新增", "删除", "净增"], rows, [LEFT, RIGHT, RIGHT, RIGHT, RIGHT])
        lines.append("")
    else:
        lines.append("本次没有取到逐仓库的提交与改动明细。")
        lines.append("")

    if missing:
        lines.append("> 本次未取到以下仓库的提交统计：%s。" % "、".join(_cell(name) for name in missing))
    else:
        lines.append("所有仓库都取到了提交统计。")
    lines.append("")
    return lines


def _section_languages(data):
    """语言表：按占比降序，列出全部语言。"""
    languages = list(data.get("languages") or [])
    lines = ["## 语言", ""]
    if not languages:
        lines.append("本次没有取到语言数据，相关指标留空。")
        lines.append("")
        return lines

    languages.sort(key=lambda item: -(item.get("percent") or 0))
    total_bytes = data.get("language_bytes")
    if total_bytes is None:
        total_bytes = _sum(item.get("bytes") for item in languages)

    lines.append("共 %d 种语言 · 合计 %s。" % (len(languages), _byte_size(total_bytes)))
    lines.append("")

    rows = []
    for item in languages:
        rows.append(
            [
                _cell(item.get("name")),
                _pct(item.get("percent")),
                _num(item.get("bytes")),
                _num(item.get("repos")),
            ]
        )
    percent_total = _sum(item.get("percent") for item in languages)
    rows.append(
        [
            "**合计**",
            "**%s**" % _pct(percent_total),
            "**%s**" % _num(total_bytes),
            DASH,
        ]
    )
    lines += _table(["语言", "占比", "字节", "仓库数"], rows, [LEFT, RIGHT, RIGHT, RIGHT])
    lines.append("")
    lines.append("占比按各仓库语言字节数汇总后计算；各项之和为 %s，差额来自四舍五入。" % _pct(percent_total))
    lines.append("")
    return lines


def _section_notes(data):
    """说明：数据来源、更新方式、时区、口径差异。"""
    windows = data.get("windows") or {}
    search = data.get("search") or {}
    calendar = data.get("calendar") or {}
    git_totals = (data.get("git") or {}).get("totals") or {}
    year_commits = (windows.get("year") or {}).get("totalCommitContributions")
    calendar_total = calendar.get("total")
    search_commits = search.get("commits_total")
    git_commits = git_totals.get("commits")
    repos = data.get("repos") or []
    user = data.get("user") or {}
    generated = data.get("generated_at") or DASH
    zone = data.get("timezone") or TZ_NAME

    lines = ["## 说明", ""]
    lines.append(
        "- **数据来源**：GitHub GraphQL 贡献统计（贡献窗口、贡献日历、连续记录）、REST 搜索接口"
        "（按作者匹配的提交 / PR / Issue / 评审）、以及各仓库的语言字节与提交改动统计。"
    )
    lines.append("- **更新方式**：GitHub Actions 定时任务每小时整点拉取数据，重写 `build/data.json` 与本页。")
    lines.append("- **统计时区**：%s；本页所有日期按北京时间展示。" % zone)
    lines.append(
        "- **窗口口径**：今日 / 本周 / 本月 / 近一年按自然日、自然周、自然月、滚动一年在 UTC+8 切窗，"
        "周跨月时「本周」与「本月」的部分日期重叠，两列不可相加。"
    )
    lines.append(
        "- **搜索口径**：搜索接口按作者匹配，只覆盖能被搜索到的公开仓库与其分支，因此提交数（%s）"
        "小于贡献窗口（%s）属正常现象；两套口径不能相加，也不能互相换算。" % (_num(search_commits), _num(year_commits))
    )
    lines.append(
        "- **两个 Issue 数**：概览里的「我名下仓库里未关闭的 Issue」（%s）是仓库维度的待办；"
        "搜索通道里的「我创建的 Issue」（%s）是按作者统计的、我本人开出的 Issue，两者对象不同。"
        % (_num(((data.get("totals") or {}).get("open_issues"))), _num(search.get("issues_total")))
    )
    lines.append(
        "- **日历口径**：贡献日历合计 %s 次，与「近一年」提交数 %s 不是同一统计对象（日历按贡献日计、"
        "覆盖的贡献类型更多），两者不完全相等属正常。" % (_num(calendar_total), _num(year_commits))
    )
    git_repo_count = len((data.get("git") or {}).get("repos") or [])
    if git_repo_count:
        lines.append(
            "- **代码改动口径**：只统计本人名下 %d 个公开仓库、按作者匹配，共 %s 次提交，"
            "是贡献统计的子集，与「近一年」的 %s 次提交不同口径。"
            % (git_repo_count, _num(git_commits), _num(year_commits))
        )
    else:
        lines.append(
            "- **代码改动口径**：只统计本人名下公开仓库、按作者匹配，是贡献统计的子集，"
            "与「近一年」的 %s 次提交不同口径。" % _num(year_commits)
        )
    if repos:
        lines.append(
            "- **仓库范围**：只统计公开仓库，私有仓库不计入；仓库表、Star / Fork / 体积合计、"
            "语言字节都只覆盖这 %d 个公开仓库（账户资料里的公开仓库数同为 %s）。"
            % (len(repos), _num(user.get("public_repos")))
        )
    else:
        lines.append("- **仓库范围**：只统计公开仓库，私有仓库不计入。")
    lines.append("- **渲染**：本页由 `scripts/stats_page.py` 从 `build/data.json` 生成，请勿手工编辑。")
    if generated != DASH:
        lines.append("- **本页生成时间**：%s（%s）。" % (generated, zone))
    lines.append("")
    return lines


# ---------------------------------------------------------------- 入口


def render(data):
    """把 data.json 的内容渲染成完整的 Markdown 文档字符串。"""
    data = data or {}
    lines = []
    lines += _section_header(data)
    lines += _section_overview(data)
    lines += _section_contributions(data)
    lines += _section_streaks(data)
    lines += _section_distribution(data)
    lines += _section_repos(data)
    lines += _section_git(data)
    lines += _section_languages(data)
    lines += _section_notes(data)
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="生成完整统计页 stats.md")
    parser.add_argument("--data", default="build/data.json", help="数据文件路径（默认 build/data.json）")
    parser.add_argument("--out", default="stats.md", help="输出文件路径（默认 stats.md）")
    args = parser.parse_args(argv)

    with open(args.data, "r", encoding="utf-8") as handle:
        data = json.load(handle)

    markdown = render(data)

    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir and not os.path.isdir(out_dir):
        os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(markdown)

    print("已生成 %s（%d 字符）" % (args.out, len(markdown)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
