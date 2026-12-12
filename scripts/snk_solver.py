#!/usr/bin/env python3
"""最优吃贡献格贪吃蛇求解器（参考 Platane/snk 思路，纯标准库）。

核心规则：
  1) 仅以非零贡献格（level 1..4）为目标，优先清扫低等级再到高等级；
  2) BFS 寻找最近目标，并用尾部可达性 / 自由空间检查防止自锁；
  3) 若当前口袋无法安全到达目标，自动执行追尾（tail-chase）或最大连通域脱困；
  4) 自动选择能 100% 清空棋盘的最大蛇身长度上限。
"""

from collections import deque

COLS = 53
ROWS = 7
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def lvl(count):
    count = int(count or 0)
    if count <= 0:
        return 0
    if count <= 2:
        return 1
    if count <= 5:
        return 2
    if count <= 9:
        return 3
    return 4


def extract_grid(data):
    """从 data.json 导出 grid[col][row]（贡献次数）。"""
    grid = [[0 for _ in range(ROWS)] for _ in range(COLS)]
    weeks = ((data or {}).get("calendar") or {}).get("weeks") or []
    for c, week in enumerate(weeks[:COLS]):
        for r, day in enumerate((week or [])[:ROWS]):
            grid[c][r] = int((day or {}).get("count") or 0)
    return grid


def _bfs_to_goals(head, blocked, goals):
    """BFS 找 head 到 goals 集合任一点的最短路径（返回含终点、不含起点的点列）。"""
    if head in goals:
        return []
    q = deque([head])
    parent = {head: None}
    while q:
        u = q.popleft()
        ux, uy = u
        for dx, dy in DIRS:
            v = (ux + dx, uy + dy)
            vx, vy = v
            if not (0 <= vx < COLS and 0 <= vy < ROWS):
                continue
            if v in parent or v in blocked:
                continue
            parent[v] = u
            if v in goals:
                path = []
                cur = v
                while cur != head:
                    path.append(cur)
                    cur = parent[cur]
                path.reverse()
                return path
            q.append(v)
    return None


def _flood_count(start, blocked, limit=60):
    """统计从 start 出发最多能到达多少空闲格（用于防自锁评估）。"""
    if start in blocked:
        return 0
    q = deque([start])
    seen = {start}
    while q and len(seen) < limit:
        ux, uy = q.popleft()
        for dx, dy in DIRS:
            v = (ux + dx, uy + dy)
            if 0 <= v[0] < COLS and 0 <= v[1] < ROWS and v not in seen and v not in blocked:
                seen.add(v)
                q.append(v)
    return len(seen)


def _simulate_path(snake, cur_cap, max_len, path, remaining):
    """预演蛇沿 path 前进，返回 (sim_snake, sim_cap, sim_remaining)。"""
    sim_snake = deque(snake)
    sim_rem = dict(remaining)
    cap = cur_cap
    for nx, ny in path:
        ate = (nx, ny) in sim_rem
        if ate:
            del sim_rem[(nx, ny)]
            cap = min(max_len, cap + 1)
        sim_snake.appendleft((nx, ny))
        while len(sim_snake) > cap:
            sim_snake.pop()
    return sim_snake, cap, sim_rem


def _is_safe_after(sim_snake, sim_rem):
    """吃完后是否安全：能追到尾巴，或自由连通域足够大且留有余地。"""
    if not sim_rem:
        return True
    head = sim_snake[0]
    tail = sim_snake[-1]
    body_blocked = set(list(sim_snake)[:-1])
    if _bfs_to_goals(head, body_blocked, {tail}) is not None:
        return True
    free_area = _flood_count(head, body_blocked, limit=len(sim_snake) + 12)
    return free_area >= len(sim_snake) + 6


def _run_solver(grid, start, max_len, max_steps=3200):
    remaining = {}
    for c in range(COLS):
        for r in range(ROWS):
            lv = lvl(grid[c][r])
            if lv > 0:
                remaining[(c, r)] = lv

    total_targets = len(remaining)
    if total_targets == 0:
        demo = [(c, 0) for c in range(10)]
        bodies = [[demo[max(0, i - k)] for k in range(min(i + 1, 5))] for i in range(len(demo))]
        return {
            "path": demo,
            "bodies": bodies,
            "eaten_at": {},
            "cleared": True,
            "max_len": 5,
            "total_targets": 0,
        }

    snake = deque([start])
    cur_cap = 4
    steps = [start]
    eaten_at = {}

    if start in remaining:
        del remaining[start]
        eaten_at[start] = 0
        cur_cap = min(max_len, cur_cap + 1)

    bodies = [list(snake)]
    stagnant = 0

    while remaining and len(steps) < max_steps:
        head = snake[0]
        body_list = list(snake)
        blocked = set(body_list[:-1]) if len(body_list) > 1 else set()
        min_lv = min(remaining.values())
        low_goals = {p for p, lv in remaining.items() if lv == min_lv}

        chosen_path = None
        for goals in (low_goals, set(remaining.keys())):
            cand = _bfs_to_goals(head, blocked, goals)
            if cand:
                sim_s, _, sim_r = _simulate_path(snake, cur_cap, max_len, cand, remaining)
                if stagnant > 90 or _is_safe_after(sim_s, sim_r):
                    chosen_path = cand
                    break

        if chosen_path is None:
            # 追尾脱困或选最大自由空间的邻居走一步
            tail_path = _bfs_to_goals(head, blocked, {snake[-1]}) if len(snake) > 2 else None
            if tail_path:
                chosen_path = [tail_path[0]]
            else:
                best_step = None
                best_score = -1e9
                nearest_target = min(
                    remaining.keys(),
                    key=lambda p: abs(p[0] - head[0]) + abs(p[1] - head[1]),
                )
                for dx, dy in DIRS:
                    nx, ny = head[0] + dx, head[1] + dy
                    if not (0 <= nx < COLS and 0 <= ny < ROWS):
                        continue
                    if (nx, ny) in blocked:
                        continue
                    area = _flood_count((nx, ny), blocked, limit=max_len + 16)
                    dist = abs(nx - nearest_target[0]) + abs(ny - nearest_target[1])
                    score = area * 10 - dist
                    if score > best_score:
                        best_score = score
                        best_step = (nx, ny)
                if best_step is None:
                    break
                chosen_path = [best_step]

        ate_any = False
        for nx, ny in chosen_path:
            if (nx, ny) in remaining:
                del remaining[(nx, ny)]
                eaten_at[(nx, ny)] = len(steps)
                cur_cap = min(max_len, cur_cap + 1)
                ate_any = True
            snake.appendleft((nx, ny))
            while len(snake) > cur_cap:
                snake.pop()
            steps.append((nx, ny))
            bodies.append(list(snake))
            if len(steps) >= max_steps or not remaining:
                break

        stagnant = 0 if ate_any else stagnant + len(chosen_path)

    return {
        "path": steps,
        "bodies": bodies,
        "eaten_at": eaten_at,
        "cleared": len(remaining) == 0,
        "max_len": max_len,
        "total_targets": total_targets,
    }


def solve_snk(grid, start=(0, 0)):
    """尝试多个蛇身长度上限，返回能 100% 吃光贡献格的最长视觉蛇路径。"""
    best = None
    for cap in (22, 16, 12, 8, 5, 3):
        res = _run_solver(grid, start, max_len=cap)
        if best is None or len(res["eaten_at"]) > len(best["eaten_at"]):
            best = res
        if res["cleared"]:
            return res
    return best
