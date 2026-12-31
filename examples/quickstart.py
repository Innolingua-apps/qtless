"""Six circuits, one call each (and a batched landscape scan); qtless picks the method."""
import numpy as np

import qtless as ql

# 1. A 1000-qubit GHZ state: all Clifford -> stabilizer engine
ghz = ql.Circuit(1000)
ghz.h(0)
for q in range(999):
    ghz.cx(q, q + 1)
print("GHZ-1000      ", ql.simulate(ghz, "Z0 Z999", shots=3))

# 2. 24-qubit random circuit: fits -> exact state vector
print("random-24     ", ql.simulate(ql.random_circuit(24, 10), "Z0 Z1"))

# 3. 200 qubits, shallow: each observable's light cone is tiny -> exact
print("shallow-200   ", ql.simulate(ql.random_circuit(200, 4), {"Z100": 1.0, "X3 X4": 0.5}))

# 4. 1-D kicked Ising, 60 qubits, 8 steps: far too wide for a state vector, but Z30's backward light
#    cone is 15 qubits -> exact (the plan explains the choice)
c = ql.Circuit(60)
for _ in range(8):
    for q in range(60):
        c.rx(0.6, q)
    for par in (0, 1):
        for q in range(par, 59, 2):
            c.rzz(-np.pi / 2, q, q + 1)
r = ql.simulate(c, "Z30")
print("kicked-ising  ", r)
print(r.plan.explain())

# 5. Same circuit with 1% depolarizing noise per gate -> Pauli propagation, with an error bound
print("noisy         ", ql.simulate(c, "Z30", depolarizing=0.01))

# 6. QAOA-style gradients: exact, all parameters, ~3 circuit evaluations
g, b = ql.Param("gamma"), ql.Param("beta")
qaoa = ql.Circuit(12)
for q in range(12):
    qaoa.h(q)
for q in range(12):
    qaoa.rzz(2 * g, q, (q + 1) % 12)
for q in range(12):
    qaoa.rx(2 * b, q)
cost = {f"Z{q} Z{(q + 1) % 12}": 1.0 for q in range(12)}
val, grad = ql.StateVector(12).gradient(qaoa, cost, {"gamma": 0.4, "beta": 0.3})
print(f"QAOA          <C>={val:.4f}  dC/dgamma={grad['gamma']:.4f}  dC/dbeta={grad['beta']:.4f}")

# ...and a 64-point landscape scan in one batched pass
gs = np.linspace(0, np.pi, 64)
landscape = ql.StateVector(12, batch=64).run(qaoa, {"gamma": gs, "beta": np.full(64, 0.3)}).expectation(cost)
print(f"QAOA scan     best gamma={gs[np.argmin(landscape)]:.3f}  min <C>={landscape.min():.4f}")
