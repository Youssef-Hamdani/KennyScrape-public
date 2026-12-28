# Personal Code Style Guide

## Core Principle

Optimize for minimum cognitive lookup cost and uninterrupted thought flow.

Code should be instantly parsable without scrolling or backtracking.

---

## Function Definitions

* Keep function signatures inline whenever possible.
* Avoid multiline argument definitions unless absolutely necessary.
* Prefer max ~120 chars over multiline splitting.

Good:
def decode_vin(car: Car, client: VpicClient = None) -> VinDecodeResult:

Bad:
def decode_vin(
car: Car,
client: VpicClient = None
) -> VinDecodeResult:

---

## Variable Naming

Variables must be instantly meaningful.

Rule:
minimum length that preserves immediate meaning.

Bad:
x, data, result, info, obj

Good:
decoded_vin
vehicle_details
branch_inventory
sold_comparison

Avoid vague compression.

ALSO avoid putting paragraphs for variable definition no vehicle_details_that_need_extraction_and_enrichement
find the perfect middle of understanding and readability

---

## Aliasing

Alias long chains only when it improves locality.

Good:
vehicle_details = car.more_details

Bad:
x = car.more_details

Alias names must preserve meaning.

---

## Nesting

Prefer flat logic.

Avoid deep nesting.
Prefer early returns.

Good:
if not vin:
    return None

Bad:
if vin:
if ...

---

## Functions

Functions should usually do one thing.

Target:
20–40 lines.

Split when semantic responsibility changes.

---

## Formatting

Use Pascal for function definitions and snake_case for variables and params



---


## Naming Stability

If something is named once, keep it stable across the project.

Avoid:
vehicle_details -> details -> car_data

Keep:
vehicle_details

---

## Comments

Use comments only for intent, never for obvious code.

---

## Abstractions

Do not introduce abstraction unless it removes real repetition or complexity.

Avoid decorative patterns.

---

## Readability Priority

Priority order:

1. Immediate meaning
2. Minimal backtracking
3. Flat structure
4. Stable naming
5. Compact headers
6. Standard conventions
