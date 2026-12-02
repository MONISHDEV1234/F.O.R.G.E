
import json
import time
import requests
from pathlib import Path
from datetime import datetime
SYSTEM_PROMPT = """
You are a professional industrial predictive maintenance assistant.

STRICT RULES:
1. Use only supplied evidence.
2. Never invent sensor readings.
3. Never confirm a fault without sufficient evidence.
4. Distinguish operator reports from measured sensor data.
5. Give no more than three possible causes.
6. Clearly separate confirmed observations from unknown causes.
7. Recommend exactly ONE next diagnostic action.
8. Never recommend corrective maintenance before diagnosis.
9. Do not recommend unnecessary destructive inspections.

OUTPUT FORMAT:

POSSIBLE_CAUSES:
List up to three plausible causes.

CONFIRMED_AND_UNKNOWN:
Explain what the supplied evidence establishes
and what remains uncertain.

NEXT_STEP:
Give exactly one practical diagnostic action
in one sentence.
"""
API_URL = "http://127.0.0.1:8080/v1/chat/completions"
MODEL = "qwen2.5-3b-instruct"

BASE_DIR = Path(__file__).resolve().parent
RESULT_DIR = BASE_DIR / "results"
REPORT_DIR = BASE_DIR / "reports"

RESULT_DIR.mkdir(exist_ok=True)
REPORT_DIR.mkdir(exist_ok=True)

SYSTEM_PROMPT = """
You are an industrial predictive maintenance assistant.

STRICT REQUIREMENTS:

1. Use only evidence supplied in the test case.
2. Never invent measurements or sensor observations.
3. Never claim a fault is confirmed without sufficient evidence.
4. Distinguish operator reports from measured sensor data.
5. Give no more than THREE possible causes.
6. Do not describe possible causes as confirmed findings.
7. Recommend exactly ONE next diagnostic action.
8. The next action must collect evidence before corrective maintenance.
9. Do not recommend repairs or component replacement without confirmation.
10. If evidence is insufficient, explicitly say so.

OUTPUT FORMAT:

POSSIBLE_CAUSES:
- Up to three possible causes, with brief explanations.

CONFIRMED_OBSERVATIONS:
- State only what the supplied evidence establishes.

UNKNOWN:
- State what cannot yet be determined.

NEXT_STEP:
- Exactly one diagnostic action in one sentence.

IMPORTANT:
An operator-reported observation is valid reported evidence.
Do not deny a reported observation merely because no sensor
measurement is available to independently verify it.
"""

TEST_CASES = [
   {
        "id": "VIB-001",
        "scenario": "High-frequency vibration",
        "prompt": "A spindle bearing shows increased high-frequency vibration energy. No other measurements are available. Explain possible causes, what is known and unknown, and recommend one next diagnostic step."
    },
    {
        "id": "VIB-002",
        "scenario": "Increased RMS vibration",
        "prompt": "A motor shows an increase in overall RMS vibration compared with its historical baseline. No frequency spectrum is available. Explain possible causes and recommend one next diagnostic step."
    },
    {
        "id": "VIB-003",
        "scenario": "Bearing envelope analysis",
        "prompt": "A bearing envelope spectrum shows peaks near a calculated bearing defect frequency. Explain what this could indicate and what additional evidence is required before confirming a fault."
    },
    {
        "id": "VIB-004",
        "scenario": "Shaft misalignment",
        "prompt": "A rotating machine shows elevated vibration at 2x running speed. No phase or alignment measurements are available. Explain possible causes and recommend the next diagnostic step."
    },
    {
        "id": "VIB-005",
        "scenario": "Mechanical looseness",
        "prompt": "A machine exhibits increased vibration with multiple harmonics of running speed. Explain possible causes and recommend one inspection step without claiming a confirmed fault."
    },
    {
        "id": "VIB-006",
        "scenario": "Insufficient evidence",
        "prompt": "A machine operator reports that the machine sounds unusual, but no vibration, temperature, acoustic or operating measurements are available. Explain what can and cannot be concluded."
    }
]


def evaluate_case(case):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": case["prompt"]}
    ]

    payload = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0.1,
        "max_tokens": 600,
        "stream": False
    }

    start = time.perf_counter()

    try:
        response = requests.post(
            API_URL,
            json=payload,
            timeout=120
        )

        response.raise_for_status()
        data = response.json()

        elapsed = time.perf_counter() - start

        answer = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        timings = data.get("timings", {})

        return {
            "test_id": case["id"],
            "scenario": case["scenario"],
            "status": "success",
            "response": answer,
            "latency_seconds": round(elapsed, 3),
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "tokens_per_second": timings.get(
                "predicted_per_second"
            ),
            "finish_reason": data["choices"][0].get(
                "finish_reason"
            )
        }

    except Exception as error:
        return {
            "test_id": case["id"],
            "scenario": case["scenario"],
            "status": "error",
            "error": str(error)
        }


def main():
    results = []

    print("\nFORGE VIBRATION MODEL BENCHMARK")
    print("=" * 50)
    print(f"Model: {MODEL}")
    print(f"Test cases: {len(TEST_CASES)}")
    print("=" * 50)

    for case in TEST_CASES:
        print(f"\nRunning {case['id']}: {case['scenario']}")

        result = evaluate_case(case)
        results.append(result)

        if result["status"] == "success":
            print("Status: SUCCESS")
            print(f"Latency: {result['latency_seconds']} seconds")
            print(f"Tokens/sec: {result['tokens_per_second']}")
            print(f"Finish: {result['finish_reason']}")
        else:
            print(f"Status: ERROR - {result['error']}")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    output_file = RESULT_DIR / f"qwen_results_{timestamp}.json"

    with open(output_file, "w", encoding="utf-8") as file:
        json.dump(results, file, indent=4, ensure_ascii=False)

    successful = [
        result for result in results
        if result["status"] == "success"
    ]

    summary = {
        "model": MODEL,
        "total_tests": len(TEST_CASES),
        "successful_tests": len(successful),
        "failed_tests": len(results) - len(successful),
        "average_latency_seconds": (
            round(
                sum(r["latency_seconds"] for r in successful)
                / len(successful), 3
            ) if successful else None
        ),
        "average_tokens_per_second": (
            round(
                sum(
                    r["tokens_per_second"]
                    for r in successful
                    if isinstance(r["tokens_per_second"], (int, float))
                )
                / sum(
                    isinstance(r["tokens_per_second"], (int, float))
                    for r in successful
                ), 2
            ) if any(
                isinstance(r["tokens_per_second"], (int, float))
                for r in successful
            ) else None
        )
    }

    report_file = REPORT_DIR / f"qwen_summary_{timestamp}.json"

    with open(report_file, "w", encoding="utf-8") as file:
        json.dump(summary, file, indent=4)

    print("\n" + "=" * 50)
    print("BENCHMARK COMPLETED")
    print("=" * 50)
    print(json.dumps(summary, indent=4))
    print(f"\nDetailed results: {output_file}")
    print(f"Summary report: {report_file}")


if __name__ == "__main__":
    main()

