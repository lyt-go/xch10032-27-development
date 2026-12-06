#!/usr/bin/env python3
"""查阅申请待补档 A/B/C 叙事场景的端到端核验脚本（仅用标准库）。

用法：
    python3 scripts/verify_retrieval_scenario.py [BASE_URL]

默认 BASE_URL=http://127.0.0.1:8000。脚本会先调用 /api/retrieval/reset-scenario
把标准场景恢复到叙事起点，然后按任务描述的顺序操作并断言：

  1. 旧窗 W01 预受理 B（只签可领取申请，无交付证明）；
  2. 接班窗 W02 收到申请人再次领取；
  3. 档案员递交 B 的正式补档，资料整编回传关联原申请的补档凭据，并中断旧窗响应；
  4. 发送前核查（旧窗未交付 → 下一次领取可继续；另一分支用例验证旧窗已交付 → 核实原回执）；
  5. 两处分别尝试交付 B（W01 先真实送达，W02 同凭据重复尝试 → 对账核实原回执）；
  6. 刷新待补档列表，检查：可继续的窗口、真实 B 送达（唯一）、C 仍待核（非不存在）；
  7. 已交 A 回查原发送号；A 已有材料可先行办结；无证据不能把 C 登记为已证实不存在。

退出码 0 表示全部断言通过。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
BASE = BASE.rstrip("/")

failures: list[str] = []
checks: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    checks.append((name, bool(ok), detail))
    flag = "PASS" if ok else "FAIL"
    print(f"[{flag}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        failures.append(f"{name}: {detail}")


def call(method: str, path: str, body: dict | None = None, *, expect_error: bool = False):
    url = f"{BASE}{path}"
    data = None
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"detail": raw}
        if expect_error:
            return exc.code, payload
        raise AssertionError(f"{method} {path} -> HTTP {exc.code}: {payload}") from exc


def must_ok(name: str, status: int, payload: dict, key: str | None = None):
    ok = status == 200 and payload.get("ok", False) is True
    record(name, ok, f"status={status} message={payload.get('message') or payload.get('detail')}")
    if not ok:
        raise SystemExit(1)
    return payload.get(key) if key else payload


def main() -> int:
    print(f"== 查阅申请待补档场景核验，目标 {BASE} ==")

    # 0. 健康检查 + 重置场景
    status, health = call("GET", "/api/health")
    record("后端健康检查", status == 200 and health.get("ok") is True, str(health))
    status, reset = call("POST", "/api/retrieval/reset-scenario", {})
    must_ok("重置 A/B/C 标准场景", status, reset)

    # 1. 初始列表：A 已交付留发送号；B 待补档；C 待核
    status, board0 = call("GET", "/api/retrieval/pending?case_id=1")
    case0 = board0["cases"][0]
    mats0 = {m["code"]: m for m in case0["materials"]}
    record("初始 A 已交付且有发送号",
           mats0["A"]["status"] == "已交付" and bool(mats0["A"]["send_no"]),
           f"A={mats0['A']['status']} send={mats0['A']['send_no']}")
    record("初始 B 处于待补档且无送达证明",
           mats0["B"]["status"] == "待补档" and not mats0["B"]["send_no"],
           f"B={mats0['B']['status']}")
    record("初始 C 尚未查清（待核，未证实不存在）",
           mats0["C"]["status"] == "待核" and mats0["C"]["missing_confirmed"] is False
           and mats0["C"]["conclusion"] is None,
           f"C={mats0['C']['status']} conclusion={mats0['C']['conclusion']}")

    # 2. 已交 A → 回查原发送号
    a_send = mats0["A"]["send_no"]
    status, send_verify = call("GET", f"/api/retrieval/send-numbers/{a_send}/verify")
    must_ok("回查 A 的原发送号", status, send_verify)
    record("A 发送号台账核对一致", send_verify.get("verified") is True
           and send_verify["matched"]["material_code"] == "A",
           send_verify.get("message", ""))

    # 3. 旧窗 W01 预受理 B（种子已存在，幂等返回；只签可领取申请）
    status, pre = call("POST", "/api/retrieval/cases/1/materials/B/preaccept",
                       {"window_id": "W01", "operator": "周受理"})
    pre = must_ok("旧窗 W01 下达 B 补答预受理", status, pre)
    claim_w01 = pre["claim"]
    record("W01 只签了可领取申请（状态=已签可领取）",
           claim_w01["state"] == "已签可领取" and claim_w01["signed"] is True,
           f"claim={claim_w01['claim_no']} kind={claim_w01['kind']}")

    # 4. 接班窗 W02 收到申请人再次领取
    status, claim2 = call("POST", "/api/retrieval/cases/1/materials/B/claims",
                          {"window_id": "W02", "kind": "再次领取", "operator": "吴接班"})
    claim2 = must_ok("接班窗 W02 登记客户再次领取", status, claim2)
    claim_w02 = claim2["claim"]
    record("W02 再次领取申请有效", claim_w02["window_id"] == "W02"
           and claim_w02["state"] == "已签可领取", claim_w02["claim_no"])

    # 5. 发送前核查（交付前）：旧窗未交付 → 下一次领取可继续
    status, rc1 = call("POST", "/api/retrieval/cases/1/materials/B/resend-check", {})
    rc1 = must_ok("发送前核查（旧窗默认 W01）", status, rc1)
    record("核查分支①：旧窗 W01 尚未交付", rc1["old_window"]["delivered"] is False,
           f"interrupted={len(rc1['old_window']['interrupted_attempts'])}")
    record("核查分支①：接班窗 W02 下一次领取可继续",
           rc1["next_pickup"] is not None and rc1["next_pickup"]["window_id"] == "W02"
           and rc1["next_pickup"]["continuable"] is True,
           rc1.get("recommendation", ""))

    # 6. 档案员递交 B 正式补档 → 资料整编回传凭据 + 中断旧窗响应
    status, supp = call("POST", "/api/hydrology_archive/9/supplement-return",
                        {"case_id": 1, "material_code": "B", "signer": "钱档案",
                         "signed_at": "2026-12-06 09:20:00"})
    supp = must_ok("档案员递交 B 正式补档并回传凭据", status, supp)
    cred = supp["credential"]
    record("补档凭据与原申请/A-B 材料/整编档案关联",
           cred["case_no"] == "CR-LS-2026-1206-01" and cred["material_code"] == "B"
           and cred["source_archive_id"] == 9 and cred["used"] is False,
           f"credential={cred['code']} signer={cred['signer']}")
    interrupted = supp["interrupted_attempts"]
    record("旧窗 W01 在途响应被中断",
           len(interrupted) == 1 and interrupted[0]["window_id"] == "W01"
           and interrupted[0]["status"] == "interrupted",
           ", ".join(a["attempt_no"] for a in interrupted))
    record("整编档案 9 流转为已补档并回填凭据号",
           supp["archive"]["status"] == "已补档" and supp["archive"]["补档凭据号"] == cred["code"],
           f"archive_status={supp['archive']['status']}")

    # 凭据重复回传幂等
    status, supp2 = call("POST", "/api/hydrology_archive/9/supplement-return",
                         {"case_id": 1, "material_code": "B", "signer": "钱档案"})
    must_ok("补档凭据回传幂等", status, supp2)
    record("同一档案不重复生成凭据", supp2.get("duplicated") is True
           and supp2["credential"]["code"] == cred["code"], supp2["credential"]["code"])

    # 7. 凭据回传后再核查：凭据有效未核销
    status, rc2 = call("POST", "/api/retrieval/cases/1/materials/B/resend-check",
                       {"window_id": "W01"})
    rc2 = must_ok("凭据回传后再次发送核查", status, rc2)
    record("核查时补档凭据仍为有效未使用",
           rc2["credential"] is not None and rc2["credential"]["code"] == cred["code"]
           and rc2["credential"]["used"] is False, rc2["credential"]["code"])

    # 8. 两处分别尝试交付 B —— 第一次：旧窗 W01（已受理/预受理窗口，凭实际签返）
    status, d1 = call("POST", "/api/retrieval/cases/1/materials/B/deliver",
                      {"window_id": "W01", "credential_code": cred["code"], "operator": "周受理"})
    d1 = must_ok("第一处交付尝试：旧窗 W01 交付 B", status, d1)
    record("W01 首次交付 outcome=delivered", d1["outcome"] == "delivered", d1["message"])
    b_delivery_w01 = d1["delivery"]
    record("真实 B 送达：生成可核对发送号与回执",
           bool(b_delivery_w01["send_no"]) and bool(b_delivery_w01["receipt_no"])
           and b_delivery_w01["window_id"] == "W01",
           f"send={b_delivery_w01['send_no']} receipt={b_delivery_w01['receipt_no']}")
    record("凭据只承担一次已受理答复（W01 核销）",
           d1["answer"]["status"] == "已受理答复" and d1["answer"]["credential_code"] == cred["code"]
           and d1["credential"]["used"] is True,
           f"answer={d1['answer']['answer_no']}")
    b_send = b_delivery_w01["send_no"]
    b_receipt = b_delivery_w01["receipt_no"]

    # 发送号可回查
    status, b_send_verify = call("GET", f"/api/retrieval/send-numbers/{b_send}/verify")
    must_ok("回查 B 的发送号", status, b_send_verify)
    record("B 发送号在台账可核对", b_send_verify.get("verified") is True, b_send_verify.get("message", ""))

    # 9. 第二处交付尝试：接班窗 W02 用同一凭据 → 必须对账，不二次送达
    status, d2 = call("POST", "/api/retrieval/cases/1/materials/B/deliver",
                      {"window_id": "W02", "credential_code": cred["code"], "operator": "吴接班"})
    d2 = must_ok("第二处交付尝试：新窗 W02 交付 B（重复）", status, d2)
    record("W02 重复尝试 outcome=duplicate_reconciled",
           d2["outcome"] == "duplicate_reconciled", d2["message"])
    record("重复尝试核实的是 W01 原回执，且未产生第二条送达",
           d2["reconciliation"] is not None
           and d2["reconciliation"]["original_window_id"] == "W01"
           and d2["reconciliation"]["send_no"] == b_send
           and d2["reconciliation"]["receipt_no"] == b_receipt
           and d2["receipt_verified"] is True,
           f"original={d2['reconciliation'] and d2['reconciliation']['receipt_no']}")

    # 显式核实原回执接口
    status, rv = call("POST", "/api/retrieval/cases/1/materials/B/verify-receipt",
                      {"receipt_no": b_receipt})
    must_ok("显式核实 B 原回执", status, rv)
    record("原回执核实标记落库", rv["delivery"]["receipt_verified"] is True, rv["message"])

    # 10. 允许办结已有材料 A（不影响 B/C 继续）
    status, close_a = call("POST", "/api/retrieval/cases/1/materials/A/complete",
                           {"note": "A 已交付且发送号核对一致，先行办结"})
    close_a = must_ok("先行办结已有材料 A", status, close_a)
    record("A 办结而申请仍待补档（C 未清）", close_a["material"]["status"] == "已办结"
           and close_a["case_status"] == "待补档", f"A={close_a['material']['status']} case={close_a['case_status']}")

    # 11. C 继续核对；无证据不得登记不存在
    status, chk = call("POST", "/api/retrieval/cases/1/materials/C/check",
                       {"result": "继续核对", "note": "继续比对王家坝站2016年汛期测流簿，仍未查清",
                        "operator": "郑档案"})
    chk = must_ok("登记 C 的继续核对进展", status, chk)
    record("C 核对后仍为待核", chk["material"]["status"] == "待核"
           and chk["material"]["missing_confirmed"] is False, chk["message"])

    status, bad = call("POST", "/api/retrieval/cases/1/materials/C/check",
                       {"result": "已证实不存在", "note": "想直接结案"}, expect_error=True)
    record("无证据把 C 写成已证实不存在被拒绝(400)", status == 400,
           str(bad.get("detail"))[:80])

    # 12. 刷新待补档列表（最终检查）
    status, board = call("GET", "/api/retrieval/pending?case_id=1")
    must_ok("刷新待补档列表", status, board)
    final = board["cases"][0]
    nc = final["narrative_check"]

    record("终检① 可继续的窗口被明确标出（接班窗 W02）",
           final["continuable_window"] is not None
           and final["continuable_window"]["window_id"] == "W02",
           json.dumps(final["continuable_window"], ensure_ascii=False)[:160])

    bcheck = nc["b_real_delivery"]
    record("终检② 真实 B 送达：恰好一条送达、一个答复、凭据只核销一次",
           bcheck["delivered"] is True and bcheck["delivery_count"] == 1
           and bcheck["answer_count"] == 1 and bcheck["credential_use_count"] == 1
           and bool(bcheck["delivery"]["send_no"]),
           f"deliveries={bcheck['delivery_count']} answers={bcheck['answer_count']} "
           f"cred_used={bcheck['credential_use_count']} send={bcheck['delivery']['send_no']}")

    b_attempts = [a for a in final["attempts"] if a["material_code"] == "B"]
    delivered_attempts = [a for a in b_attempts if a["status"] == "delivered"]
    reconciled_attempts = [a for a in b_attempts if a["status"] == "reconciled"]
    record("终检② 两处尝试均留痕：1 次交付成功 + 1 次对账核实",
           len(delivered_attempts) == 1 and len(reconciled_attempts) == 1
           and {a["window_id"] for a in delivered_attempts} == {"W01"}
           and {a["window_id"] for a in reconciled_attempts} == {"W02"},
           f"statuses={[(a['window_id'], a['status']) for a in b_attempts]}")

    record("终检② B 唯一送达记录的回执已核实",
           bcheck["delivery"]["receipt_verified"] is True
           and bcheck["delivery"]["receipt_no"] == b_receipt,
           f"receipt_verified={bcheck['delivery']['receipt_verified']}")

    ccheck = nc["c_still_verifying"]
    record("终检③ C 仍待核且未被写成已证实不存在",
           ccheck["status"] == "待核" and ccheck["missing_confirmed"] is False
           and ccheck["conclusion"] is None and ccheck["must_not_be_confirmed_missing"] is True,
           f"C={ccheck['status']} conclusion={ccheck['conclusion']}")

    record("列表汇总仍把该申请列为待补档", final["status"] == "待补档"
           and "CR-LS-2026-1206-01" in board["c_still_verifying"],
           f"case_status={final['status']} c_pending_list={board['c_still_verifying']}")

    # 13. 分支覆盖：全新申请 D —— 旧窗已交付后再次发送 → 核查发现并核实原回执
    status, created = call("POST", "/api/retrieval/cases", {
        "title": "分支核验：旧窗已交付材料的重发对账",
        "applicant": "分支核验员",
        "materials": [{"code": "D", "name": "材料D（旧窗先行交付）", "status": "待申请"}],
    })
    created = must_ok("登记分支用例申请", status, created)
    case_d = created["case"]["id"]
    status, _ = call("POST", f"/api/retrieval/cases/{case_d}/materials/D/preaccept",
                     {"window_id": "W01"})
    must_ok("分支用例旧窗预受理 D", status, _)
    status, dd1 = call("POST", f"/api/retrieval/cases/{case_d}/materials/D/deliver",
                       {"window_id": "W01"})
    dd1 = must_ok("分支用例旧窗首次交付 D", status, dd1)
    d_send = dd1["delivery"]["send_no"]
    status, rc_d = call("POST", f"/api/retrieval/cases/{case_d}/materials/D/resend-check",
                         {"window_id": "W01"})
    rc_d = must_ok("分支用例重发前核查", status, rc_d)
    record("分支② 核查发现旧窗已交付并给出原回执",
           rc_d["old_window"]["delivered"] is True
           and rc_d["old_window"]["original_receipt"] is not None
           and rc_d["old_window"]["original_receipt"]["send_no"] == d_send,
           rc_d.get("recommendation", ""))
    status, dd2 = call("POST", f"/api/retrieval/cases/{case_d}/materials/D/deliver",
                        {"window_id": "W01"})
    dd2 = must_ok("分支用例旧窗重复发送 D", status, dd2)
    record("分支② 重复发送被对账为核实原回执，不产生第二条送达",
           dd2["outcome"] == "duplicate_reconciled"
           and dd2["reconciliation"]["send_no"] == d_send,
           dd2["message"][:100])

    # 14. 既有通用资源动作也支持“缺件待补档”状态（资料整编工作台）
    status, act = call("POST", "/api/hydrology_archive/6/actions", {"action": "缺件待补档"})
    record("资料整编通用动作支持 缺件待补档→待补档", status == 200 and act.get("ok") is True
           and act["entry"]["status"] == "待补档", act.get("message", ""))
    status, arch6 = call("GET", "/api/hydrology_archive/6")
    record("整编档案 6 状态落库为待补档", status == 200 and arch6["status"] == "待补档", arch6.get("status"))

    print("\n== 核验结果汇总 ==")
    passed = sum(1 for _, ok, _ in checks if ok)
    print(f"通过 {passed}/{len(checks)} 项断言")
    if failures:
        print("失败项：")
        for f in failures:
            print("  - " + f)
        return 1
    print("全部场景断言通过：可继续的窗口(W02)、真实 B 唯一送达(W01 凭据核销)、C 仍待核。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
