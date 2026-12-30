"""从 stdin 读 JSON，取指定 key 的紧凑 JSON 输出。

存在理由（2026-12-30）：gatekeeper-cli.sh 的内联 payload 棘轮（--max-payload 88）已顶到 89。
把 cmd_adjudicate 里那条 python3 -c 的 json 提取下沉成本脚本，载荷回到 88。
CLI 的内联块只降不升，禁止再往 shell 里塞 -c 逻辑。
"""
import json
import sys


def main(argv=None) -> int:
    """argv[1] = 要取的 key；解析失败 rc=2（调用方已用 2>/dev/null 兜底）。"""
    ns = argv if argv is not None else sys.argv
    key = ns[1] if len(ns) > 1 else ""
    try:
        obj = json.load(sys.stdin)
    except ValueError:
        return 2
    val = obj.get(key) if isinstance(obj, dict) else None
    print(json.dumps(val if val is not None else {}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
