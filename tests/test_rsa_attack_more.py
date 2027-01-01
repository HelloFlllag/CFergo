# -*- coding: utf-8 -*-
"""RSA 攻击补充测试：CRT / Fermat / Wiener / 共模 / Hastad。"""

from __future__ import annotations

from lib import rsa_attack as ra


def test_crt():
    assert ra.crt([2, 3, 2], [3, 5, 7]) == 23


def test_integer_nth_root():
    assert ra.integer_nth_root(27, 3) == 3
    assert ra.integer_nth_root(28, 3) == 3


def test_factor_fermat_close_primes():
    p, q = 10007, 10009
    assert ra.factor_fermat(p * q) == (p, q)


def test_attack_wiener_known_vector():
    assert ra.attack_wiener(90581, 17993) == 5


def test_attack_common_modulus():
    n, e1, e2, m = 3233, 17, 13, 65
    c1, c2 = pow(m, e1, n), pow(m, e2, n)
    assert ra.attack_common_modulus(c1, c2, e1, e2, n) == m


def test_attack_hastad_broadcast():
    primes = [1000003, 1000033, 1000037, 1000039]
    moduli = [primes[0] * primes[1], primes[1] * primes[2],
              primes[2] * primes[3]]
    m, e = 123456, 3
    ciphers = [pow(m, e, n) for n in moduli]
    assert ra.attack_hastad(ciphers, [e, e, e], moduli) == m
