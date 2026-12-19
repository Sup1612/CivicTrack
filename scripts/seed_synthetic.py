"""OWNER: M1 (loader). Input: data/synthetic/seed-<seed>/ produced by M2's ct_synth (bundle layout in docs/02_CONTRACTS.md s7).
TODO(M1): insert rows in dependency order: panchayats/blocks -> habitations(M3 table, via bulk copy) -> assets -> technicians -> raters -> tickets -> evidence -> towers/nodes/edges (M3 tables)."""
import argparse

ap = argparse.ArgumentParser(); ap.add_argument("--seed", type=int, default=42); a = ap.parse_args()
raise SystemExit(f"TODO(M1): load data/synthetic/seed-{a.seed}/")
