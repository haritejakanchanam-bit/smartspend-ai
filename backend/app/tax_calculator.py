"""Transparent, deliberately scoped Indian individual-tax estimate for TY 2026-27.

Amounts entered here are user-provided taxable amounts. This is not an ITR filing
engine: complex exemptions, loss set-off, agricultural income, AMT, treaty relief,
and surcharge cases are surfaced as unsupported instead of guessed.
"""

from decimal import Decimal, ROUND_HALF_UP


ZERO = Decimal("0.00")
TY_2026_27_START = "2026-04-01"
TY_2026_27_END = "2027-03-31"
RULE_SOURCES = [
    "https://www.indiabudget.gov.in/doc/memo.pdf#page=9",
    "https://www.incometaxindia.gov.in/documents/20117/43006/Income-tax-Act-2025_2026_2026-08-25_10-41-45_a1d3cd_en.pdf/b6240d88-c54c-d2b6-04ee-5703d0bcde4f#page=195",
    "https://www.incometaxindia.gov.in/documents/d/guest/income_tax_act_2025_as_amended_by_fa_act_2026-pdf#page=258",
    "https://www.incometax.gov.in/iec/foportal/help/all-topics/e-filing-services/income-and-tax-estimator-um",
    "https://cbic-gst.gov.in/gst-invoice-rules.html",
    "https://www.incometax.gov.in/iec/foportal/help/all-topics/e-filing-services/tax-payments?mobile-app=1",
    "https://www.incometaxindia.gov.in/w/section-80cce-21",
    "https://www.incometax.gov.in/iec/foportal/help/individual-business-profession?mobile-app=1",
]

NEW_SLABS = (
    (Decimal("400000"), Decimal("0.00")),
    (Decimal("800000"), Decimal("0.05")),
    (Decimal("1200000"), Decimal("0.10")),
    (Decimal("1600000"), Decimal("0.15")),
    (Decimal("2000000"), Decimal("0.20")),
    (Decimal("2400000"), Decimal("0.25")),
    (None, Decimal("0.30")),
)

OLD_GENERAL_SLABS = (
    (Decimal("250000"), Decimal("0.00")),
    (Decimal("500000"), Decimal("0.05")),
    (Decimal("1000000"), Decimal("0.20")),
    (None, Decimal("0.30")),
)
OLD_SENIOR_SLABS = (
    (Decimal("300000"), Decimal("0.00")),
    (Decimal("500000"), Decimal("0.05")),
    (Decimal("1000000"), Decimal("0.20")),
    (None, Decimal("0.30")),
)
OLD_SUPER_SENIOR_SLABS = (
    (Decimal("500000"), Decimal("0.00")),
    (Decimal("1000000"), Decimal("0.20")),
    (None, Decimal("0.30")),
)


def _money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _slab_tax(income, slabs):
    income = max(_money(income), ZERO)
    lower = ZERO
    tax = ZERO
    for upper, rate in slabs:
        taxable = income - lower if upper is None else min(income, upper) - lower
        if taxable > ZERO:
            tax += taxable * rate
        if upper is None or income <= upper:
            break
        lower = upper
    return tax.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _format(value):
    return format(_money(value), ".2f")


def _basic_exemption(regime, profile):
    if regime == "new":
        return Decimal("400000")
    if profile.residential_status == "resident" and profile.age_band == "80_plus":
        return Decimal("500000")
    if profile.residential_status == "resident" and profile.age_band == "60_to_79":
        return Decimal("300000")
    return Decimal("250000")


def _regime_tax(regime, profile, incomes, deductions):
    salary = sum((_money(row.amount) for row in incomes if row.source == "salary"), ZERO)
    taxable_salary = max(salary - min(salary, Decimal("75000") if regime == "new" else Decimal("50000")), ZERO)

    regular_sources = {"business", "freelance", "rental", "interest", "other"}
    regular = taxable_salary + sum(
        (_money(row.amount) for row in incomes if row.source in regular_sources), ZERO
    )

    gain_rows = [row for row in incomes if row.source == "capital_gains"]
    stcg = sum((_money(row.amount) for row in gain_rows if row.gain_type == "stcg_196"), ZERO)
    ltcg_197 = sum((_money(row.amount) for row in gain_rows if row.gain_type == "ltcg_197"), ZERO)
    ltcg_198 = sum((_money(row.amount) for row in gain_rows if row.gain_type == "ltcg_198"), ZERO)
    capital_gains = stcg + ltcg_197 + ltcg_198

    eligible_deductions = ZERO
    for row in deductions:
        if row.regime != regime or not row.eligibility_confirmed:
            continue
        category = row.category.strip().lower().replace(" ", "")
        if regime == "old" and category in {"80c", "80ccc", "80ccd(1)"}:
            eligible_deductions += _money(row.eligible_amount)
    if regime == "old":
        # Sections 80C, 80CCC and 80CCD(1) share this overall ceiling.
        eligible_deductions = min(eligible_deductions, Decimal("150000"))

    regular = max(regular - eligible_deductions, ZERO)
    # Under sections 196, 197 and 198, a resident individual can use an
    # unused basic exemption amount against the covered gain. This version
    # accepts one special-rate category at a time so it never allocates the
    # same unused exemption to more than one category.
    exemption_shortfall = (
        max(_basic_exemption(regime, profile) - regular, ZERO)
        if profile.residential_status == "resident" else ZERO
    )
    exemption_used = min(capital_gains, exemption_shortfall)
    gain_reduction = exemption_used
    taxable_stcg = max(stcg - gain_reduction, ZERO)
    gain_reduction -= min(stcg, gain_reduction)
    taxable_ltcg_197 = max(ltcg_197 - gain_reduction, ZERO)
    gain_reduction -= min(ltcg_197, gain_reduction)
    taxable_ltcg_198 = max(ltcg_198 - gain_reduction, ZERO)
    total_income = regular + capital_gains - exemption_used

    if regime == "new":
        slabs = NEW_SLABS
        standard_deduction = min(salary, Decimal("75000"))
    else:
        if profile.residential_status == "resident" and profile.age_band == "80_plus":
            slabs = OLD_SUPER_SENIOR_SLABS
        elif profile.residential_status == "resident" and profile.age_band == "60_to_79":
            slabs = OLD_SENIOR_SLABS
        else:
            slabs = OLD_GENERAL_SLABS
        standard_deduction = min(salary, Decimal("50000"))

    base_tax_regular = _slab_tax(regular, slabs)
    special_gain_tax = (
        taxable_stcg * Decimal("0.20")
        + taxable_ltcg_197 * Decimal("0.125")
        + max(taxable_ltcg_198 - Decimal("125000"), ZERO) * Decimal("0.125")
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    tax_before_rebate = base_tax_regular + special_gain_tax
    rebate = ZERO
    if profile.residential_status == "resident":
        if regime == "new":
            if total_income <= Decimal("1200000"):
                rebate = min(base_tax_regular, Decimal("60000"))
            else:
                marginal_relief = max(tax_before_rebate - (total_income - Decimal("1200000")), ZERO)
                rebate = min(base_tax_regular, marginal_relief)
        elif total_income <= Decimal("500000"):
            rebate = min(base_tax_regular, Decimal("12500"))

    tax_after_rebate = max(tax_before_rebate - rebate, ZERO)
    # TY 2026-27 surcharge begins above ₹50 lakh. This module stops before that
    # threshold because full surcharge marginal-relief treatment of special-rate
    # income is not implemented here.
    surcharge = ZERO
    cess = (tax_after_rebate + surcharge) * Decimal("0.04")
    final_tax = (tax_after_rebate + surcharge + cess).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

    return {
        "regime": regime,
        "total_income": _format(total_income),
        "salary_income": _format(salary),
        "standard_deduction": _format(standard_deduction),
        "other_deductions": _format(eligible_deductions),
        "regular_income_tax": _format(base_tax_regular),
        "capital_gains_tax": _format(special_gain_tax),
        "capital_gains_basic_exemption_used": _format(exemption_used),
        "rebate": _format(rebate),
        "surcharge": _format(surcharge),
        "cess": _format(cess),
        "estimated_tax": _format(final_tax),
        "tax_components": [
            {"label": "Tax on salary and other regular income", "amount": _format(base_tax_regular)},
            {"label": "Tax on capital gains", "amount": _format(special_gain_tax)},
            {"label": "Rebate", "amount": _format(-rebate)},
            {"label": "Health and education cess (4%)", "amount": _format(cess)},
        ],
        "_total_income": total_income,
        "_tax_before_rebate": tax_before_rebate,
    }


def calculate_tax_estimate(profile, incomes, deductions, payments):
    unconfirmed_income = [row.id for row in incomes if not row.confirmed_taxable]
    unconfirmed_deductions = [row.id for row in deductions if not row.eligibility_confirmed]
    supported_old_categories = {"80c", "80ccc", "80ccd(1)"}
    unsupported_deductions = [
        row.id for row in deductions
        if row.regime == "new" or row.category.strip().lower().replace(" ", "") not in supported_old_categories
    ]
    total_income_before_deductions = sum((_money(row.amount) for row in incomes), ZERO)
    gain_types = {row.gain_type for row in incomes if row.source == "capital_gains"}
    unconfirmed_payments = [row for row in payments if not row.user_marked_supported]
    warnings = []
    if profile.residential_status == "resident_not_ordinary":
        warnings.append("Resident but not ordinarily resident cases depend on foreign income and source rules that this version does not calculate yet.")
    if not getattr(profile, "income_data_complete", False):
        warnings.append("Confirm that you have added every income source you expect this tax year before using the estimate.")
    if unconfirmed_income:
        warnings.append("Confirm the taxable amount and category for every income item before using this estimate.")
    if unconfirmed_deductions:
        warnings.append("Confirm which deduction amounts you are eligible to claim before using this estimate.")
    if unsupported_deductions:
        warnings.append("This version includes only confirmed old-regime deductions under 80C, 80CCC and 80CCD(1), up to their shared ₹1.5 lakh limit. Other deductions are saved for tracking but are not included in estimates yet.")
    if total_income_before_deductions > Decimal("5000000"):
        warnings.append("Income above ₹50 lakh needs surcharge and marginal-relief calculations that this version does not provide.")
    if len(gain_types) > 1:
        warnings.append("This version can estimate one capital-gains tax category at a time. Separate or review mixed capital-gains cases with a tax professional.")
    if not incomes:
        warnings.append("Add at least one income item to calculate tax.")

    if warnings:
        return {
            "tax_year": "2026-27",
            "status": "needs_more_information",
            "warnings": warnings,
            "regime_comparison": None,
            "selected_regime": profile.selected_regime,
            "tax_paid": None,
            "remaining_tax": None,
            "possible_refund": None,
            "sources": RULE_SOURCES,
        }

    old_result = _regime_tax("old", profile, incomes, deductions)
    new_result = _regime_tax("new", profile, incomes, deductions)
    selected = new_result if profile.selected_regime == "new" else old_result
    paid = sum((_money(row.amount) for row in payments if row.user_marked_supported), ZERO)
    unverified_paid = sum((_money(row.amount) for row in unconfirmed_payments), ZERO)
    due = _money(selected["estimated_tax"]) - paid

    def public_result(result):
        return {key: value for key, value in result.items() if not key.startswith("_")}

    return {
        "tax_year": "2026-27",
        "status": "estimate",
        "warnings": [],
        "regime_comparison": {
            "old": public_result(old_result),
            "new": public_result(new_result),
            "lower_tax_regime": "new" if _money(new_result["estimated_tax"]) <= _money(old_result["estimated_tax"]) else "old",
            "difference": _format(abs(_money(new_result["estimated_tax"]) - _money(old_result["estimated_tax"]))),
        },
        "selected_regime": profile.selected_regime,
        "estimated_tax": selected["estimated_tax"],
        "tax_paid": _format(paid),
        "tax_paid_not_checked": _format(unverified_paid),
        "payment_note": "Only payments you marked as checked against a statement or receipt are subtracted. SmartSpend does not verify tax payments with the government." if unconfirmed_payments else "These are payments you marked as checked against your own statements or receipts; SmartSpend does not verify them with the government.",
        "remaining_tax": _format(max(due, ZERO)),
        "possible_refund": _format(max(-due, ZERO)),
        "selected_breakdown": public_result(selected),
        "data_completeness": "user_entered",
        "regime_choice_note": "Business or professional income can limit when you may change tax choices. This comparison does not check your past choices or confirm which option you can select." if any(row.source in {"business", "freelance"} for row in incomes) else None,
        "sources": RULE_SOURCES,
    }
