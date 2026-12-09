"""Create synthetic demo data in data/ (run once: python make_sample_logs.py).

  orders.csv       small, well-structured process (choice, parallel, loop)
  spaghetti.xes    larger, noisy process: 6 phases of related activities with many random jumps
  loan.bpmn        small BPMN model
"""
import csv
import random
from pathlib import Path

random.seed(7)
out = Path(__file__).parent / "data"
out.mkdir(exist_ok=True)

# --- small structured log (CSV)
def order_case():
    t = ["Register order"]
    t += random.sample(["Check stock", "Check credit"], 2)  # parallel
    if random.random() < 0.8:
        t += ["Approve order"]
        for _ in range(random.choice([1, 1, 1, 2])):  # loop
            t += ["Pick items", "Pack items"]
        t += ["Ship order", "Send invoice"]
        if random.random() < 0.3:
            t += ["Handle complaint"]
        t += ["Receive payment"]
    else:
        t += ["Reject order", "Notify customer"]
    return t


with open(out / "orders.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["case_id", "activity", "timestamp"])
    for c in range(1, 301):
        for i, a in enumerate(order_case()):
            w.writerow([f"c{c}", a, f"2026-01-01T{i // 60:02d}:{i % 60:02d}:00"])

# --- larger noisy log (XES)
phases = {
    "Intake": ["Receive request", "Log request", "Classify request", "Assign owner", "Acknowledge"],
    "Analysis": ["Collect data", "Analyse data", "Check history", "Estimate effort", "Review estimate", "Clarify details"],
    "Approval": ["Prepare offer", "Internal review", "Manager approval", "Legal check", "Revise offer", "Send offer"],
    "Execution": ["Plan work", "Order material", "Start work", "Quality check", "Fix defect", "Report progress", "Finish work"],
    "Billing": ["Create invoice", "Check invoice", "Send invoice", "Remind customer", "Receive payment", "Book payment"],
    "Closing": ["Collect feedback", "Archive documents", "Update records", "Close case"],
}
names = list(phases.values())


def noisy_case():
    t = []
    for acts in names:
        k = random.randint(max(2, len(acts) - 3), len(acts))
        part = random.sample(acts, k)
        if random.random() < 0.7:  # mostly in "natural" order, sometimes shuffled
            part.sort(key=acts.index)
        t += part
        if random.random() < 0.12:  # random jump to another phase
            t += random.sample(random.choice(names), 2)
    return t


with open(out / "spaghetti.xes", "w") as f:
    f.write('<?xml version="1.0" encoding="UTF-8"?>\n<log xes.version="1.0">\n')
    for c in range(1, 801):
        f.write(f'<trace><string key="concept:name" value="c{c}"/>\n')
        for a in noisy_case():
            f.write(f'<event><string key="concept:name" value="{a}"/></event>\n')
        f.write("</trace>\n")
    f.write("</log>\n")

# --- small BPMN model
(out / "loan.bpmn").write_text("""<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL">
  <process id="p">
    <startEvent id="s"/>
    <task id="t1" name="Receive application"/>
    <parallelGateway id="g1"/>
    <task id="t2" name="Check identity"/>
    <task id="t3" name="Check credit score"/>
    <parallelGateway id="g2"/>
    <exclusiveGateway id="g3"/>
    <task id="t4" name="Approve loan"/>
    <task id="t5" name="Reject loan"/>
    <exclusiveGateway id="g4"/>
    <task id="t6" name="Notify customer"/>
    <endEvent id="e"/>
    <sequenceFlow sourceRef="s" targetRef="t1"/>
    <sequenceFlow sourceRef="t1" targetRef="g1"/>
    <sequenceFlow sourceRef="g1" targetRef="t2"/>
    <sequenceFlow sourceRef="g1" targetRef="t3"/>
    <sequenceFlow sourceRef="t2" targetRef="g2"/>
    <sequenceFlow sourceRef="t3" targetRef="g2"/>
    <sequenceFlow sourceRef="g2" targetRef="g3"/>
    <sequenceFlow sourceRef="g3" targetRef="t4"/>
    <sequenceFlow sourceRef="g3" targetRef="t5"/>
    <sequenceFlow sourceRef="t4" targetRef="g4"/>
    <sequenceFlow sourceRef="t5" targetRef="g4"/>
    <sequenceFlow sourceRef="g4" targetRef="t6"/>
    <sequenceFlow sourceRef="t6" targetRef="e"/>
  </process>
</definitions>
""")
print("written to", out)
