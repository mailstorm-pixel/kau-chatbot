# -*- coding: utf-8 -*-
"""AI 사용량 보고. data/usage.jsonl (질문마다 한 줄) 을 읽어 질문 하나당 평균 비용을 보여 준다.

실행: .venv/bin/python cost.py
"""
import json
import os

from chat import USAGE_LOG, USD_KRW

if not os.path.exists(USAGE_LOG):
    print("아직 기록이 없어요. 챗봇에 질문을 해 보세요.")
    raise SystemExit
rows = [json.loads(l) for l in open(USAGE_LOG, encoding="utf-8") if l.strip()]
ai = [r for r in rows if r.get("input_tokens")]
print(f"전체 질문 {len(rows)}개 (AI 부른 질문 {len(ai)}개, 안 부른 질문 {len(rows) - len(ai)}개)")
if ai:
    tin = sum(r["input_tokens"] for r in ai)
    tout = sum(r["output_tokens"] for r in ai)
    usd = sum(r["cost_usd"] for r in ai)
    print(f"읽은 토큰 {tin:,} / 쓴 토큰 {tout:,}")
    print(f"총비용 ${usd:.4f} (약 {usd * USD_KRW:.1f}원)")
    print(f"AI 부른 질문 1개당 평균: 읽기 {tin // len(ai):,} + 쓰기 {tout // len(ai):,} 토큰,"
          f" ${usd / len(ai):.5f} (약 {usd / len(ai) * USD_KRW:.2f}원)")
    print(f"질문 1만 개면 약 {usd / len(ai) * 10000 * USD_KRW:,.0f}원")
    print(f"평균 응답 시간 {sum(r['seconds'] for r in ai) / len(ai):.1f}초")
