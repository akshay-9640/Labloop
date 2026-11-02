"""Independent reference cases for the Summit SnAr benchmark (docs/SCIENCE.md, section 9).

Standard library only. This is a separate re-implementation of the published model
equations used to check a future adapter; it is NOT the adapter and NOT Summit itself.
The comparison against an installed Summit 0.8.9 has not been run yet.
Model attribution and license: ../THIRD_PARTY_NOTICES.md.
"""

import math
import unittest

M = [159.09, 71.12, 210.21, 210.21, 261.33]  # g/mol: DFNB, pyrrolidine, ortho, para, bis
STEPS = 2000

# name: (tau min, equiv_pldn, conc_dfnb M, temperature C), (sty kg m^-3 h^-1, e_factor)
REFERENCE = {
    "doc_example_10pct": ((0.65, 1.4, 0.14, 39.0), (1197.3009, 62.52111)),
    "lower_corner": ((0.5, 1.0, 0.1, 30.0), (412.3500, 235.21098)),
    "center": ((1.25, 3.0, 0.3, 75.0), (2358.8655, 17.18351)),
    "upper_corner": ((2.0, 5.0, 0.5, 120.0), (36.2884, 847.58420)),
    "short_hot_rich": ((0.5, 2.0, 0.5, 120.0), (8984.8076, 11.38138)),
    "long_cold_lean": ((2.0, 1.0, 0.1, 30.0), (272.1420, 88.41471)),
}


def snar(tau, equiv, conc, temp, kelvin_offset=273.71):
    """Fixed-step RK4 of the Hone et al. 2017 kinetics as parameterized in Summit 0.8.9."""
    t_ref, t = 90 + kelvin_offset, temp + kelvin_offset  # 273.71 reproduces Summit, see SCIENCE.md
    k = [0.6 * kr * math.exp(-ea / 8.314e-3 * (1 / t - 1 / t_ref))
         for kr, ea in ((57.9, 33.3), (2.70, 35.3), (0.865, 38.9), (1.63, 44.8))]

    def f(c):
        a, b, p, q, _ = c
        return [-(k[0] + k[1]) * a * b,
                -(k[0] + k[1]) * a * b - k[2] * b * p - k[3] * b * q,
                k[0] * a * b - k[2] * b * p,
                k[1] * a * b - k[3] * b * q,
                k[2] * b * p + k[3] * b * q]

    c, h = [conc, equiv * conc, 0.0, 0.0, 0.0], tau / STEPS
    for _ in range(STEPS):
        k1 = f(c)
        k2 = f([x + h / 2 * d for x, d in zip(c, k1)])
        k3 = f([x + h / 2 * d for x, d in zip(c, k2)])
        k4 = f([x + h * d for x, d in zip(c, k3)])
        c = [x + h / 6 * (a + 2 * b + 2 * g + d) for x, a, b, g, d in zip(c, k1, k2, k3, k4)]
    q_tot = 5 / tau  # mL/min through a 5 mL reactor
    sty = max(60 * M[2] * c[2] / tau, 1e-6)
    waste = q_tot * 0.789 + 1e-3 * q_tot * sum(M[i] * c[i] for i in (0, 1, 3, 4))
    # Reproduce np.isclose(c[2], 0.0)'s default absolute tolerance in upstream.
    e_factor = min(waste / (1e-3 * M[2] * c[2] * q_tot), 1e3) if c[2] > 1e-8 else 1e3
    return sty, e_factor, c


class SnarReferenceCases(unittest.TestCase):
    def test_tabulated_values_reproduce(self):
        for name, (x, (sty, e)) in REFERENCE.items():
            got_sty, got_e, _ = snar(*x)
            self.assertAlmostEqual(got_sty / sty, 1.0, delta=1e-5, msg=name)  # table is rounded
            self.assertAlmostEqual(got_e / e, 1.0, delta=1e-5, msg=name)  # table is rounded

    def test_ring_and_amine_mass_balances(self):
        for name, ((tau, equiv, conc, temp), _) in REFERENCE.items():
            c = snar(tau, equiv, conc, temp)[2]
            self.assertAlmostEqual((c[0] + c[2] + c[3] + c[4]) / conc, 1.0, delta=1e-9, msg=name)
            self.assertAlmostEqual((c[1] + c[2] + c[3] + 2 * c[4]) / (equiv * conc), 1.0, delta=1e-9, msg=name)

    def test_solvent_flow_positive_over_whole_domain(self):
        # Worst case is conc_dfnb=0.5 M, equiv=5 with reservoirs of 2.0 M and 4.2 M.
        self.assertGreater(1 - 0.5 / 2.0 - 5 * 0.5 / 4.2, 0.15)

    def test_sty_has_analytic_ceiling(self):
        ceiling = 60 * M[2] * 0.5 / 0.5  # product <= inlet DFNB <= 0.5 M, tau >= 0.5 min
        self.assertAlmostEqual(ceiling, 12612.6, places=6)
        for x, _ in REFERENCE.values():
            self.assertLess(snar(*x)[0], ceiling)

    def test_e_factor_exceeds_summit_declared_bound(self):
        # Summit declares e_factor bounds [0, 500] but clips at 1000; validation must not use 500.
        self.assertGreater(snar(*REFERENCE["upper_corner"][0])[1], 500)

    def test_kelvin_offset_effect_is_small_but_nonzero(self):
        for x, _ in REFERENCE.values():
            a, b = snar(*x)[0], snar(*x, kelvin_offset=273.15)[0]
            self.assertLess(abs(a - b) / a, 0.02)
            self.assertGreater(abs(a - b) / a, 1e-8)


if __name__ == "__main__":
    unittest.main()
