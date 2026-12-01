"""headless 入口：
  python -m toolbox.cli info  all|cpu|mem|gpu|disk|pci [--fixtures DIR] [--json out.json]
  python -m toolbox.cli tools [--fixtures DIR]
GUI 只是这层核心的壳。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import __version__
from .core.sources import Source
from .core import hwinfo, toolcheck


def main(argv=None):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--fixtures", help="离线快照目录（如 probes/v620），不给则真机采集")
    main_ap = argparse.ArgumentParser(prog="toolbox", description=f"Linux 工具箱 v{__version__}")
    subp = main_ap.add_subparsers(dest="cmd", required=True)
    p_info = subp.add_parser("info", parents=[common], help="硬件信息总览")
    p_info.add_argument("what", nargs="?", default="all", choices=["all", "cpu", "mem", "gpu", "disk", "pci"])
    p_info.add_argument("--json", dest="json_out", help="另存 JSON 报告")
    subp.add_parser("tools", parents=[common], help="工具探测 + 安装建议")

    p_bench = subp.add_parser("bench", parents=[common], help="基准测试")
    p_bench.add_argument("action", choices=["list", "run"])
    p_bench.add_argument("profile", nargs="?", help="run 时的 profile 名，或 all")
    p_bench.add_argument("--time", type=int, default=15, help="每项时长秒")
    p_bench.add_argument("--dir", default=".", help="fio 测试文件目录（选要测的盘挂载点）")
    p_bench.add_argument("--json", dest="json_out")

    p_burn = subp.add_parser("burn", parents=[common], help="烤机（带 1Hz 采样 CSV）")
    from .core.bench import BURN_SCENARIOS as _BS
    p_burn.add_argument("scenario", choices=list(_BS))
    p_burn.add_argument("--time", type=int, default=60)
    p_burn.add_argument("--csv", dest="csv_out", default="burn.csv")
    p_burn.add_argument("--synthetic", action="store_true", help="假负载假采样（开发用）")

    p_rep = subp.add_parser("report", parents=[common], help="导出报告")
    p_rep.add_argument("--html", dest="out_html")
    p_rep.add_argument("--json", dest="out_json")
    p_rep.add_argument("--burn-csv", help="叠加烤机曲线（burn --csv 产物）")
    p_rep.add_argument("--bench-json", help="叠加跑分结果（bench --json 产物）")

    p_snap = subp.add_parser("snapshot", help="把本机探针段全量存成离线快照目录（拿到别的机器离线回归）")
    p_snap.add_argument("dir", help="输出目录（如 /data/toolbox-snap/1206）")

    args = main_ap.parse_args(argv)
    src = None
    if args.cmd in ("info", "tools", "report"):
        src = Source(args.fixtures)

    if args.cmd == "info":
        rep = hwinfo.full_report(src)
        data = rep if args.what == "all" else {args.what: rep[args.what]}
        print(json.dumps(data, ensure_ascii=False, indent=2))
        if args.json_out:
            open(args.json_out, "w", encoding="utf-8").write(json.dumps(rep, ensure_ascii=False, indent=2))
    elif args.cmd == "tools":
        d = toolcheck.detect(src)
        missing = [t["tool"] for t in d["tools"] if not t["present"]]
        print(f"包管理器: {d['pkg_manager']}")
        for t in d["tools"]:
            print(f"  [{'OK ' if t['present'] else 'MISS'}] {t['tool']:<10} {t['cn']}  ({t['group']})")
        if missing:
            print("\n缺失一键安装:")
            print("  " + toolcheck.install_cmd(d["pkg_manager"], missing))

    elif args.cmd == "bench":
        from .core import bench as B
        if args.action == "list":
            for k, v in B.PROFILES.items():
                print(f"  {k:<20} [{v['group']}] {v['cn']}")
        else:
            keys = list(B.PROFILES) if args.profile == "all" else [args.profile]
            nproc = os.cpu_count() or 4
            workdir = args.dir
            params = {"time": args.time, "dir": workdir}
            sb, serr = B.prepare_stream(workdir)
            if sb:
                params["stream_bin"] = sb
            results = []
            for k in keys:
                if k == "mem-stream" and not sb:
                    print(f"▶ {B.PROFILES[k]['cn']} ...\n   跳过: {serr}")
                    continue
                print(f"▶ {B.PROFILES[k]['cn']} ...", flush=True)
                r = B.run_profile(k, params, nproc, on_line=lambda l: None)
                results.append(r)
                h = r.get("headline")
                print("   " + (f"= {h['value']} {h['unit']}  ({r['seconds']}s)" if h else f"失败: {r.get('metrics')}"))
            if args.json_out:
                open(args.json_out, "w", encoding="utf-8").write(json.dumps(results, ensure_ascii=False, indent=2))

    elif args.cmd == "burn":
        from .core import bench as B
        from .core.monitor import Sampler, SyntheticSampler
        import multiprocessing
        n = multiprocessing.cpu_count()
        session = B.BurnSession(args.scenario, args.time, n, ".")
        samp = SyntheticSampler() if args.synthetic else Sampler(synthetic=False)
        samp.start()
        print(f"▶ 烤机 [{B.BURN_SCENARIOS[args.scenario]['cn']}] {args.time}s，Ctrl-C 可提前停")
        try:
            if not args.synthetic:
                session.start()
            import time as _t
            t_end = _t.time() + args.time
            while _t.time() < t_end and (args.synthetic or session.running):
                _t.sleep(1)
        except KeyboardInterrupt:
            session.stop()
        finally:
            session.stop()
            import time as _t
            _t.sleep(1.2)
            samp.stop()
            samp.save_csv(args.csv_out)
            session.cleanup()
            rows = len(samp.rows)
            print(f"采样 {rows} 行 → {args.csv_out}")
            if rows:
                last = samp.rows[-1]
                hot = {k: v for k, v in last.items() if k.startswith(("temp_", "watt_", "rapl_"))}
                print("末秒关键读数:", json.dumps(hot, ensure_ascii=False))

    elif args.cmd == "report":
        from .core import report as R
        rep = hwinfo.full_report(src)
        bench_results = json.load(open(args.bench_json, encoding="utf-8")) if args.bench_json else None
        R.export(rep, out_html=args.out_html, out_json=args.out_json,
                 bench_results=bench_results, burn_csv=args.burn_csv)
        print("已导出:", args.out_html or "", args.out_json or "")

    elif args.cmd == "snapshot":
        from .core.sources import RecordingSource
        rec = RecordingSource()
        hwinfo.full_report(rec)          # 借 full_report 把探针全走一遍
        n = rec.save(args.dir)
        print(f"快照已保存: {args.dir}（{n} 段）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
