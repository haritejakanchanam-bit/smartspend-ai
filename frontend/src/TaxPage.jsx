import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiRequest } from "./api.js";
import {
  Calendar,
  CheckCircle2,
  Calculator,
  FileText,
  Landmark,
  Pencil,
  PiggyBank,
  Plus,
  Receipt,
  ScanLine,
  Trash2,
  TrendingUp,
  Upload,
} from "lucide-react";

const TAX_YEAR = "2026-27";

function money(value) {
  return `₹${Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

function percentageStyle(value) {
  const percentage = Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
  return { '--height-percent': `${percentage}%` };
}

function todayInTaxYear(date) {
  const today = date instanceof Date ? date : new Date();
  const start = new Date(2026, 3, 1);
  const end = new Date(2027, 2, 31);
  const chosen = today < start ? start : today > end ? end : today;
  return `${chosen.getFullYear()}-${String(chosen.getMonth() + 1).padStart(2, "0")}-${String(chosen.getDate()).padStart(2, "0")}`;
}

function TaxPage() {
  const [profile, setProfile] = useState(null);
  const [incomes, setIncomes] = useState([]);
  const [deductions, setDeductions] = useState([]);
  const [payments, setPayments] = useState([]);
  const [invoices, setInvoices] = useState([]);
  const [gstTotals, setGstTotals] = useState({ cgst: "0", sgst: "0", igst: "0", cess: "0", gst_paid: "0" });
  const [estimate, setEstimate] = useState(null);
  const [reports, setReports] = useState(null);
  const [reminders, setReminders] = useState([]);
  const [profileForm, setProfileForm] = useState({ residential_status: "", age_band: "", selected_regime: "new", income_data_complete: false });
  const [incomeForm, setIncomeForm] = useState({ source: "salary", label: "", amount: "", gain_type: "stcg_196", income_date: todayInTaxYear(), confirmed_taxable: false });
  const [deductionForm, setDeductionForm] = useState({ regime: "old", category: "80C", eligible_amount: "", description: "", eligibility_confirmed: false });
  const [paymentForm, setPaymentForm] = useState({ payment_type: "tds", amount: "", payment_date: todayInTaxYear(), reference: "", source_note: "", user_marked_supported: false });
  const [invoiceForm, setInvoiceForm] = useState({ invoice_date: todayInTaxYear(), supplier_name: "", invoice_number: "", supplier_gstin: "", invoice_value: "", cgst: "", sgst: "", igst: "", cess: "", notes: "", source: "manual" });
  const [busy, setBusy] = useState(true);
  const [scanBusy, setScanBusy] = useState(false);
  const mountedRef = useRef(false);
  const [scanReviewed, setScanReviewed] = useState(false);
  const [scanText, setScanText] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [editingIncomeId, setEditingIncomeId] = useState(null);
  const [editingDeductionId, setEditingDeductionId] = useState(null);
  const [editingPaymentId, setEditingPaymentId] = useState(null);
  const [editingInvoiceId, setEditingInvoiceId] = useState(null);

  const reload = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const [p, i, d, t, g, e, r, rem] = await Promise.all([
        apiRequest(`/api/tax/profile?tax_year=${TAX_YEAR}`),
        apiRequest(`/api/tax/income?tax_year=${TAX_YEAR}`),
        apiRequest(`/api/tax/deductions?tax_year=${TAX_YEAR}`),
        apiRequest(`/api/tax/payments?tax_year=${TAX_YEAR}`),
        apiRequest("/api/tax/gst-invoices"),
        apiRequest(`/api/tax/estimate?tax_year=${TAX_YEAR}`),
        apiRequest(`/api/tax/reports?tax_year=${TAX_YEAR}`),
        apiRequest(`/api/tax/reminders?tax_year=${TAX_YEAR}`),
      ]);
      setProfile(p);
      setProfileForm(p ? { residential_status: p.residential_status, age_band: p.age_band, selected_regime: p.selected_regime, income_data_complete: p.income_data_complete } : { residential_status: "", age_band: "", selected_regime: "new", income_data_complete: false });
      setIncomes(i);
      setDeductions(d);
      setPayments(t);
      setInvoices(g.items);
      setGstTotals(g.totals);
      setEstimate(e);
      setReports(r);
      setReminders(rem);
    } catch (loadError) {
      setError(loadError.message || "Tax details could not be loaded. Check that the backend is running.");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    if (!mountedRef.current) {
      mountedRef.current = true;
      reload();
    }
  }, [reload]);

  const groupedPayments = useMemo(() => payments.reduce((total, item) => {
    total[item.payment_type] = (total[item.payment_type] || 0) + Number(item.amount || 0);
    return total;
  }, {}), [payments]);

  async function saveProfile(event) {
    event.preventDefault();
    if (!profileForm.residential_status || !profileForm.age_band) {
      setError("Choose your tax residency and age group first.");
      return;
    }
    await submit(async () => {
      await apiRequest(`/api/tax/profile?tax_year=${TAX_YEAR}`, { method: "PUT", body: JSON.stringify(profileForm) });
      setNotice("Your tax details are saved.");
      await reload();
    });
  }

  async function saveIncome(event) {
    event.preventDefault();
    const amount = String(incomeForm.amount).trim();
    if (!/^\d+(\.\d{1,2})?$/.test(amount) || Number(amount) <= 0 || !incomeForm.label.trim()) {
      setError("Add a name and an amount above zero.");
      return;
    }
    const isSalary = incomeForm.source === "salary";
    const isCapitalGain = incomeForm.source === "capital_gains";
    const body = {
      source: incomeForm.source,
      label: incomeForm.label.trim(),
      amount: Number(amount).toFixed(2),
      amount_basis: isSalary ? "salary_before_standard_deduction" : isCapitalGain ? "taxable_gain" : "taxable_amount",
      gain_type: isCapitalGain ? incomeForm.gain_type : null,
      income_date: incomeForm.income_date,
      description: incomeForm.description || null,
      confirmed_taxable: incomeForm.confirmed_taxable,
    };
    await submit(async () => {
      await apiRequest(`/api/tax/income${editingIncomeId ? `/${editingIncomeId}` : ""}?tax_year=${TAX_YEAR}`, { method: editingIncomeId ? "PUT" : "POST", body: JSON.stringify(body) });
      setEditingIncomeId(null);
      setIncomeForm({ source: "salary", label: "", amount: "", gain_type: "stcg_196", income_date: todayInTaxYear(), confirmed_taxable: false, description: "" });
      setNotice(editingIncomeId ? "Income changes were saved." : "Income was added to your tax records.");
      await reload();
    });
  }

  async function saveDeduction(event) {
    event.preventDefault();
    const amount = String(deductionForm.eligible_amount).trim();
    if (!/^\d+(\.\d{1,2})?$/.test(amount) || Number(amount) <= 0) {
      setError("Enter the amount you are eligible to claim.");
      return;
    }
    await submit(async () => {
      await apiRequest(`/api/tax/deductions${editingDeductionId ? `/${editingDeductionId}` : ""}?tax_year=${TAX_YEAR}`, {
        method: editingDeductionId ? "PUT" : "POST", body: JSON.stringify({ ...deductionForm, eligible_amount: Number(amount).toFixed(2) }),
      });
      setEditingDeductionId(null);
      setDeductionForm({ ...deductionForm, eligible_amount: "", description: "", eligibility_confirmed: false });
      setNotice(editingDeductionId ? "Deduction changes were saved." : "Deduction was added.");
      await reload();
    });
  }

  async function savePayment(event) {
    event.preventDefault();
    const amount = String(paymentForm.amount).trim();
    if (!/^\d+(\.\d{1,2})?$/.test(amount) || Number(amount) <= 0) {
      setError("Enter a tax payment amount above zero.");
      return;
    }
    await submit(async () => {
      await apiRequest(`/api/tax/payments${editingPaymentId ? `/${editingPaymentId}` : ""}?tax_year=${TAX_YEAR}`, {
        method: editingPaymentId ? "PUT" : "POST", body: JSON.stringify({ ...paymentForm, amount: Number(amount).toFixed(2) }),
      });
      setEditingPaymentId(null);
      setPaymentForm({ ...paymentForm, amount: "", reference: "", source_note: "", user_marked_supported: false });
      setNotice(editingPaymentId ? "Tax payment changes were saved." : "Tax payment was added to your records.");
      await reload();
    });
  }

  async function saveInvoice(event) {
    event.preventDefault();
    if (invoiceForm.source === "ocr_reviewed" && !scanReviewed) {
      setError("Check every scanned detail against your bill, then mark it reviewed before saving.");
      return;
    }
    if (!invoiceForm.supplier_name.trim()) {
      setError("Enter the name shown on the bill.");
      return;
    }
    const numericFields = ["invoice_value", "cgst", "sgst", "igst", "cess"];
    const body = { ...invoiceForm };
    for (const key of numericFields) {
      if (body[key] === "") body[key] = "0.00";
      if (!/^\d+(\.\d{1,2})?$/.test(String(body[key]))) {
        setError("Check the bill amounts. Use numbers with up to two decimal places.");
        return;
      }
    }
    for (const key of numericFields) body[key] = Number(body[key]).toFixed(2);
    body.supplier_name = body.supplier_name.trim();
    body.supplier_gstin = body.supplier_gstin || null;
    body.invoice_number = body.invoice_number || null;
    await submit(async () => {
      await apiRequest(`/api/tax/gst-invoices${editingInvoiceId ? `/${editingInvoiceId}` : ""}`, { method: editingInvoiceId ? "PUT" : "POST", body: JSON.stringify(body) });
      setEditingInvoiceId(null);
      setInvoiceForm({ invoice_date: todayInTaxYear(), supplier_name: "", invoice_number: "", supplier_gstin: "", invoice_value: "", cgst: "", sgst: "", igst: "", cess: "", notes: "", source: "manual" });
      setScanReviewed(false);
      setScanText("");
      setNotice(editingInvoiceId ? "Bill changes were saved." : "Bill was added. GST totals use the amounts on the bill.");
      await reload();
    });
  }

  async function submit(action) {
    setError("");
    setNotice("");
    try { await action(); } catch (actionError) { setError(actionError.message || "Could not save that information."); }
  }

  async function removeRecord(path, label) {
    if (!window.confirm(`Remove this ${label}?`)) return;
    await submit(async () => {
      await apiRequest(path, { method: "DELETE" });
      setNotice(`${label[0].toUpperCase()}${label.slice(1)} was removed.`);
      await reload();
    });
  }

  function editIncome(item) {
    setEditingIncomeId(item.id);
    setIncomeForm({ source: item.source, label: item.label, amount: item.amount, gain_type: item.gain_type || "stcg_196", income_date: item.income_date, description: item.description || "", confirmed_taxable: item.confirmed_taxable });
  }

  function editDeduction(item) {
    setEditingDeductionId(item.id);
    setDeductionForm({ regime: item.regime, category: item.category, eligible_amount: item.eligible_amount, description: item.description || "", eligibility_confirmed: item.eligibility_confirmed });
  }

  function editPayment(item) {
    setEditingPaymentId(item.id);
    setPaymentForm({ payment_type: item.payment_type, amount: item.amount, payment_date: item.payment_date, reference: item.reference || "", source_note: item.source_note || "", user_marked_supported: item.user_marked_supported });
  }

  function editInvoice(item) {
    setEditingInvoiceId(item.id);
    setScanReviewed(false);
    setInvoiceForm({ invoice_date: item.invoice_date, supplier_name: item.supplier_name, invoice_number: item.invoice_number || "", supplier_gstin: item.supplier_gstin || "", invoice_value: item.invoice_value, cgst: item.cgst, sgst: item.sgst, igst: item.igst, cess: item.cess, notes: item.notes || "", source: item.source });
  }

  function changeInvoice(patch) {
    setInvoiceForm((current) => ({ ...current, ...patch }));
    setScanReviewed(false);
  }

  async function scanReceipt(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    setScanBusy(true);
    setScanReviewed(false);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest("/api/tax/receipt-scan", { method: "POST", body });
      const info = result.extracted || {};
      setInvoiceForm((current) => ({
        ...current,
        invoice_date: info.invoice_date ? parseDate(info.invoice_date) || "" : current.invoice_date,
        invoice_number: info.invoice_number || current.invoice_number,
        supplier_gstin: info.supplier_gstin || current.supplier_gstin,
        invoice_value: info.invoice_value || current.invoice_value,
        cgst: info.cgst || current.cgst,
        sgst: info.sgst || current.sgst,
        igst: info.igst || current.igst,
        cess: info.cess || current.cess,
        source: "ocr_reviewed",
      }));
      setScanText(result.raw_text || "");
      setNotice(result.message || "Check every scanned value against the bill.");
    } catch (scanError) {
      setError(scanError.message || "The bill could not be scanned. You can enter it by hand.");
    } finally {
      setScanBusy(false);
    }
  }

  function parseDate(value) {
    const match = String(value).match(/^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$/);
    if (!match) return null;
    let [, day, month, year] = match;
    if (year.length === 2) year = `20${year}`;
    const parsed = new Date(Number(year), Number(month) - 1, Number(day));
    if (parsed.getFullYear() !== Number(year) || parsed.getMonth() !== Number(month) - 1 || parsed.getDate() !== Number(day)) return null;
    if (parsed < new Date(2026, 3, 1) || parsed > new Date(2027, 2, 31)) return null;
    return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
  }

  const maxReportValue = useMemo(() => Math.max(1, ...(reports?.months || []).flatMap((month) => [Number(month.income_entered), Number(month.tax_paid_checked), Number(month.gst_on_invoices)])), [reports]);
  const officialSourceLabels = ["Tax rates for 2026–27", "Income-tax Act: rebates", "Income-tax Act: capital gains", "Government tax estimator", "GST invoice rules", "Advance-tax payment dates", "Section 80C shared limit", "Tax choices with business income"];

  return (
    <div className="tax-page">
      <div className="tax-intro card">
        <div className="tax-intro-icon"><Landmark size={22} /></div>
        <div>
          <div className="tax-eyebrow">TAX YEAR 2026–27</div>
          <h2>Understand your taxes</h2>
          <p>Add the income and payments from your records. SmartSpend will compare both tax choices and show how it worked out the estimate.</p>
        </div>
      </div>

      {error && <div className="tax-message error" role="alert">{error}<button type="button" onClick={() => setError("")}>Close</button></div>}
      {notice && <div className="tax-message success" role="status">{notice}<button type="button" onClick={() => setNotice("")}>Close</button></div>}
      {busy && <p className="tax-loading">Loading your saved tax details…</p>}

      <section className="tax-section card">
        <div className="tax-section-heading">
          <div><h3>About your tax</h3><p>These details help choose the right rules. You can change them later.</p></div>
          <FileText size={20} />
        </div>
        <form className="tax-form tax-profile-form" onSubmit={saveProfile}>
          <label>Where do you pay tax?
            <select value={profileForm.residential_status} onChange={(e) => setProfileForm({ ...profileForm, residential_status: e.target.value })} required>
              <option value="">Choose one</option><option value="resident">Resident and ordinarily resident</option><option value="resident_not_ordinary">Resident but not ordinarily resident</option><option value="non_resident">Non-resident</option>
            </select>
          </label>
          <label>Your age during this tax year
            <select value={profileForm.age_band} onChange={(e) => setProfileForm({ ...profileForm, age_band: e.target.value })} required>
              <option value="">Choose an age group</option><option value="under_60">Under 60</option><option value="60_to_79">60 to 79</option><option value="80_plus">80 or older</option>
            </select>
          </label>
          <label>Tax choice to show first
            <select value={profileForm.selected_regime} onChange={(e) => setProfileForm({ ...profileForm, selected_regime: e.target.value })}>
              <option value="new">New tax rules (the usual starting choice)</option><option value="old">Old tax rules</option>
            </select>
          </label>
          <label className="tax-check"><input type="checkbox" checked={profileForm.income_data_complete} onChange={(e) => setProfileForm({ ...profileForm, income_data_complete: e.target.checked })} /> I have added every type of income taxable in India that I expect this tax year.</label>
          <p className="tax-help">If you turn 60 or 80 during this year, choose the age group you reach. Tax residency depends on government rules; check it if you are unsure.</p>
          <p className="tax-help">If you add, change or remove income later, you will need to confirm this again before we show an estimate.</p>
          <button className="primary-button tax-button" type="submit">Save tax details</button>
        </form>
        {!profile && <p className="tax-help">We need your age group and tax residency before we can compare tax choices.</p>}
      </section>

      <section className="tax-section card">
        <div className="tax-section-heading">
          <div><h3>Estimated income tax</h3><p>Based on the income, deductions and tax payments you add below.</p></div>
          <Calculator size={20} />
        </div>
        {estimate?.status === "needs_profile" && <p className="tax-empty">Save your tax details above to start.</p>}
        {estimate?.status === "needs_more_information" && (
          <div className="tax-warning"><strong>We need a little more information.</strong><ul>{estimate.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul></div>
        )}
        {estimate?.status === "estimate" && (
          <>
            <div className="tax-estimate-grid">
              <div className="tax-estimate-total"><span>Estimated tax using {estimate.selected_regime} rules</span><strong>{money(estimate.estimated_tax)}</strong><small>This is an estimate based on your saved details.</small></div>
              <div className="tax-estimate-stat"><span>Payments checked on your records</span><strong>{money(estimate.tax_paid)}</strong><small>Only these are subtracted from the estimate</small></div>
              <div className="tax-estimate-stat"><span>Still to pay, estimated</span><strong>{money(estimate.remaining_tax)}</strong><small>Estimated tax minus recorded payments</small></div>
              <div className="tax-estimate-stat"><span>Possible refund, estimated</span><strong>{money(estimate.possible_refund)}</strong><small>Only if recorded payments are higher</small></div>
            </div>
            <div className="tax-regime-grid">
              {[estimate.regime_comparison.old, estimate.regime_comparison.new].map((item) => (
                <div className={`tax-regime-card ${item.regime === estimate.regime_comparison.lower_tax_regime ? "recommended" : ""}`} key={item.regime}>
                  <div><span>{item.regime === "new" ? "New tax rules" : "Old tax rules"}</span>{item.regime === estimate.regime_comparison.lower_tax_regime && <em>Lower estimate</em>}</div>
                  <strong>{money(item.estimated_tax)}</strong>
                  <small>Income after deductions: {money(item.total_income)}</small>
                </div>
              ))}
            </div>
            <p className="tax-help">{estimate.regime_comparison.lower_tax_regime === "new" ? "The new tax rules give the lower estimate from the details you entered." : "The old tax rules give the lower estimate from the details you entered."} The difference is {money(estimate.regime_comparison.difference)}.</p>
            {estimate.regime_choice_note && <p className="tax-warning">{estimate.regime_choice_note}</p>}
            <p className="tax-help">{estimate.payment_note}</p>
            {Number(estimate.tax_paid_not_checked) > 0 && <p className="tax-warning">You also entered {money(estimate.tax_paid_not_checked)} in payments that are not marked as checked. They are not subtracted from the estimate.</p>}
            <div className="tax-breakdown"><h4>How the estimate is worked out</h4>{estimate.selected_breakdown.tax_components.map((part) => <div key={part.label}><span>{part.label}</span><strong>{money(part.amount)}</strong></div>)}</div>
            {Number(estimate.selected_breakdown.capital_gains_basic_exemption_used) > 0 && <p className="tax-help">Unused basic exemption used against capital gains: {money(estimate.selected_breakdown.capital_gains_basic_exemption_used)}.</p>}
          </>
        )}
        <p className="tax-source-note">Only Tax Year 2026–27 is supported so far. This estimate does not include complex tax cases or replace the government tax calculator.</p>
        <div className="tax-source-links"><strong>Official information</strong>{(estimate?.sources || []).map((url, index) => <a key={url} href={url} target="_blank" rel="noreferrer">{officialSourceLabels[index] || "Official tax information"}</a>)}</div>
      </section>

      <div className="tax-two-column">
        <section className="tax-section card">
          <div className="tax-section-heading"><div><h3>Income for this tax year</h3><p>Enter the amount from your records. Your spending entries are not copied here.</p></div><TrendingUp size={20} /></div>
          <form className="tax-form" onSubmit={saveIncome}>
            <label>Type of income
              <select value={incomeForm.source} onChange={(e) => setIncomeForm({ ...incomeForm, source: e.target.value })}>
                <option value="salary">Salary</option><option value="business">Business profit</option><option value="freelance">Freelance profit</option><option value="rental">Taxable rent</option><option value="interest">Interest</option><option value="capital_gains">Capital gains</option><option value="other">Other income</option>
              </select>
            </label>
            <label>Name on your record<input value={incomeForm.label} onChange={(e) => setIncomeForm({ ...incomeForm, label: e.target.value })} placeholder="For example, salary from work" maxLength="120" required /></label>
            {incomeForm.source === "capital_gains" && <label>What kind of gain is it?
              <select value={incomeForm.gain_type} onChange={(e) => setIncomeForm({ ...incomeForm, gain_type: e.target.value })}>
                <option value="stcg_196">Short-term equity gain covered by Section 196 (20%)</option><option value="ltcg_197">Other long-term gain covered by Section 197 (12.5%)</option><option value="ltcg_198">Listed shares or funds covered by Section 198 (12.5% above ₹1.25 lakh)</option>
              </select>
            </label>}
            <label>{incomeForm.source === "salary" ? "Salary before the standard deduction" : incomeForm.source === "capital_gains" ? "Taxable gain after eligible costs and losses" : "Taxable amount after costs and exemptions"}
              <input type="number" min="0.01" step="0.01" value={incomeForm.amount} onChange={(e) => setIncomeForm({ ...incomeForm, amount: e.target.value })} placeholder="₹0.00" required />
            </label>
            <label>Date from your record<input type="date" min="2026-04-01" max="2027-03-31" value={incomeForm.income_date} onChange={(e) => setIncomeForm({ ...incomeForm, income_date: e.target.value })} required /></label>
            <label className="tax-check"><input type="checkbox" checked={incomeForm.confirmed_taxable} onChange={(e) => setIncomeForm({ ...incomeForm, confirmed_taxable: e.target.checked })} /> I checked the amount and tax category against my records.</label>
            {incomeForm.source === "capital_gains" && <p className="tax-help">This estimate does not compare the special 20% indexation option that may apply to some land or buildings bought before 23 July 2024. Get that case reviewed before relying on an estimate.</p>}
            <p className="tax-help">For business, freelance and rent, enter taxable profit or rent after allowed costs. Do not enter business sales as profit. If you add, change or remove income, confirm the complete income list above again.</p>
            <button className="primary-button tax-button" type="submit"><Plus size={15} /> {editingIncomeId ? "Save income changes" : "Add income"}</button>
            {editingIncomeId && <button className="tax-cancel-edit" type="button" onClick={() => { setEditingIncomeId(null); setIncomeForm({ source: "salary", label: "", amount: "", gain_type: "stcg_196", income_date: todayInTaxYear(), confirmed_taxable: false, description: "" }); }}>Cancel edit</button>}
          </form>
          <RecordList items={incomes} empty="No income added yet." onEdit={editIncome} onDelete={(item) => removeRecord(`/api/tax/income/${item.id}?tax_year=${TAX_YEAR}`, "income item")} label={(item) => `${item.label} · ${money(item.amount)}`} meta={(item) => `${item.source.replaceAll("_", " ")} · ${item.income_date} · ${item.confirmed_taxable ? "checked" : "needs checking"}`} />
        </section>

        <section className="tax-section card">
          <div className="tax-section-heading"><div><h3>Deductions and tax-saving</h3><p>Track only amounts you are eligible to claim.</p></div><PiggyBank size={20} /></div>
          <form className="tax-form" onSubmit={saveDeduction}>
            <label>Tax choice
              <select value={deductionForm.regime} onChange={(e) => setDeductionForm({ ...deductionForm, regime: e.target.value, category: e.target.value === "new" ? "80CCD(2)" : "80C" })}><option value="old">Old tax rules</option><option value="new">New tax rules</option></select>
            </label>
            <label>Deduction name<input value={deductionForm.category} onChange={(e) => setDeductionForm({ ...deductionForm, category: e.target.value })} placeholder={deductionForm.regime === "new" ? "80CCD(2)" : "For example, 80C"} required /></label>
            <label>Amount you are eligible to claim<input type="number" min="0.01" step="0.01" value={deductionForm.eligible_amount} onChange={(e) => setDeductionForm({ ...deductionForm, eligible_amount: e.target.value })} placeholder="₹0.00" required /></label>
            <label>Note (optional)<input value={deductionForm.description} onChange={(e) => setDeductionForm({ ...deductionForm, description: e.target.value })} placeholder="For example, PPF deposit" /></label>
            <label className="tax-check"><input type="checkbox" checked={deductionForm.eligibility_confirmed} onChange={(e) => setDeductionForm({ ...deductionForm, eligibility_confirmed: e.target.checked })} /> I checked that this amount is allowed for this tax choice.</label>
            <p className="tax-help">For estimates, this version counts confirmed 80C, 80CCC and 80CCD(1) amounts under the old rules, up to ₹1.5 lakh together. Other deductions can be saved, but the estimate will wait until those rules are supported.</p>
            <button className="primary-button tax-button" type="submit"><Plus size={15} /> {editingDeductionId ? "Save deduction changes" : "Add deduction"}</button>
            {editingDeductionId && <button className="tax-cancel-edit" type="button" onClick={() => { setEditingDeductionId(null); setDeductionForm({ regime: "old", category: "80C", eligible_amount: "", description: "", eligibility_confirmed: false }); }}>Cancel edit</button>}
          </form>
          <RecordList items={deductions} empty="No deductions added yet." onEdit={editDeduction} onDelete={(item) => removeRecord(`/api/tax/deductions/${item.id}?tax_year=${TAX_YEAR}`, "deduction")} label={(item) => `${item.category} · ${money(item.eligible_amount)}`} meta={(item) => `${item.regime} rules · ${item.eligibility_confirmed ? "checked" : "needs checking"}`} />
        </section>
      </div>

      <div className="tax-two-column">
        <section className="tax-section card">
          <div className="tax-section-heading"><div><h3>Tax you have paid</h3><p>Add amounts from a payslip, tax statement or payment receipt.</p></div><CheckCircle2 size={20} /></div>
          <form className="tax-form" onSubmit={savePayment}>
            <label>Payment type<select value={paymentForm.payment_type} onChange={(e) => setPaymentForm({ ...paymentForm, payment_type: e.target.value })}><option value="tds">Tax taken from pay (TDS)</option><option value="tcs">Tax collected when you paid (TCS)</option><option value="advance_tax">Advance tax</option><option value="self_assessment">Self-assessment tax</option><option value="other">Other tax payment</option></select></label>
            <label>Amount<input type="number" min="0.01" step="0.01" value={paymentForm.amount} onChange={(e) => setPaymentForm({ ...paymentForm, amount: e.target.value })} placeholder="₹0.00" required /></label>
            <label>Payment date<input type="date" min="2026-04-01" max="2027-03-31" value={paymentForm.payment_date} onChange={(e) => setPaymentForm({ ...paymentForm, payment_date: e.target.value })} required /></label>
            <label>Receipt or statement number (optional)<input value={paymentForm.reference} onChange={(e) => setPaymentForm({ ...paymentForm, reference: e.target.value })} maxLength="120" /></label>
            <label className="tax-check"><input type="checkbox" checked={paymentForm.user_marked_supported} onChange={(e) => setPaymentForm({ ...paymentForm, user_marked_supported: e.target.checked })} /> I checked this amount on a statement or receipt.</label>
            <button className="primary-button tax-button" type="submit"><Plus size={15} /> {editingPaymentId ? "Save payment changes" : "Add tax paid"}</button>
            {editingPaymentId && <button className="tax-cancel-edit" type="button" onClick={() => { setEditingPaymentId(null); setPaymentForm({ payment_type: "tds", amount: "", payment_date: todayInTaxYear(), reference: "", source_note: "", user_marked_supported: false }); }}>Cancel edit</button>}
          </form>
          <div className="tax-paid-types">{[["tds", "TDS"], ["tcs", "TCS"], ["advance_tax", "Advance tax"], ["self_assessment", "Other tax paid"]].map(([key, label]) => <div key={key}><span>{label}</span><strong>{money(groupedPayments[key])}</strong></div>)}</div>
          <RecordList items={payments} empty="No tax payments added yet." onEdit={editPayment} onDelete={(item) => removeRecord(`/api/tax/payments/${item.id}?tax_year=${TAX_YEAR}`, "tax payment")} label={(item) => `${item.payment_type.replaceAll("_", " ")} · ${money(item.amount)}`} meta={(item) => `${item.payment_date}${item.reference ? ` · ${item.reference}` : ""} · ${item.user_marked_supported ? "checked" : "entered by you"}`} />
        </section>

        <section className="tax-section card">
          <div className="tax-section-heading"><div><h3>GST on your bills</h3><p>Save the tax amounts shown on each purchase bill.</p></div><Receipt size={20} /></div>
          <div className="tax-gst-totals"><div><span>GST recorded</span><strong>{money(gstTotals.gst_paid)}</strong></div><div><span>CGST + SGST</span><strong>{money(Number(gstTotals.cgst) + Number(gstTotals.sgst))}</strong></div><div><span>IGST</span><strong>{money(gstTotals.igst)}</strong></div></div>
          <label className="tax-upload"><Upload size={17} /><span>{scanBusy ? "Reading your bill…" : "Scan a bill to fill in some details"}<small>Image scanning runs on this computer and needs Tesseract installed.</small></span><input type="file" accept="image/jpeg,image/png,image/webp" onChange={scanReceipt} disabled={scanBusy} /></label>
          {scanText && <details className="tax-scan-text"><summary>See the text read from the bill</summary><pre>{scanText}</pre></details>}
          <form className="tax-form" onSubmit={saveInvoice}>
            <label>Shop or supplier name<input value={invoiceForm.supplier_name} onChange={(e) => changeInvoice({ supplier_name: e.target.value })} required maxLength="160" /></label>
            <label>Bill date<input type="date" value={invoiceForm.invoice_date} onChange={(e) => changeInvoice({ invoice_date: e.target.value })} required /></label>
            <label>Bill number (optional)<input value={invoiceForm.invoice_number} onChange={(e) => changeInvoice({ invoice_number: e.target.value })} /></label>
            <label>Supplier GSTIN (optional)<input value={invoiceForm.supplier_gstin} onChange={(e) => changeInvoice({ supplier_gstin: e.target.value.toUpperCase() })} maxLength="15" /></label>
            <label>Bill total<input type="number" min="0" step="0.01" value={invoiceForm.invoice_value} onChange={(e) => changeInvoice({ invoice_value: e.target.value })} /></label>
            <div className="tax-gst-inputs"><label>CGST<input type="number" min="0" step="0.01" value={invoiceForm.cgst} onChange={(e) => changeInvoice({ cgst: e.target.value, igst: e.target.value ? "" : invoiceForm.igst })} /></label><label>SGST<input type="number" min="0" step="0.01" value={invoiceForm.sgst} onChange={(e) => changeInvoice({ sgst: e.target.value, igst: e.target.value ? "" : invoiceForm.igst })} /></label><label>IGST<input type="number" min="0" step="0.01" value={invoiceForm.igst} onChange={(e) => changeInvoice({ igst: e.target.value, cgst: e.target.value ? "" : invoiceForm.cgst, sgst: e.target.value ? "" : invoiceForm.sgst })} /></label><label>Cess<input type="number" min="0" step="0.01" value={invoiceForm.cess} onChange={(e) => changeInvoice({ cess: e.target.value })} /></label></div>
            <p className="tax-help">Enter either IGST or both CGST and SGST. These amounts are only what you recorded from bills; they are not automatically tax credits.</p>
            {invoiceForm.source === "ocr_reviewed" && <label className="tax-check"><input type="checkbox" checked={scanReviewed} onChange={(e) => setScanReviewed(e.target.checked)} /> I checked each scanned value against my bill.</label>}
            <button className="primary-button tax-button" type="submit"><Plus size={15} /> {editingInvoiceId ? "Save bill changes" : "Save bill"}</button>
            {editingInvoiceId && <button className="tax-cancel-edit" type="button" onClick={() => { setEditingInvoiceId(null); setInvoiceForm({ invoice_date: todayInTaxYear(), supplier_name: "", invoice_number: "", supplier_gstin: "", invoice_value: "", cgst: "", sgst: "", igst: "", cess: "", notes: "", source: "manual" }); }}>Cancel edit</button>}
          </form>
          <RecordList items={invoices} empty="No bills added yet." onEdit={editInvoice} onDelete={(item) => removeRecord(`/api/tax/gst-invoices/${item.id}`, "bill")} label={(item) => `${item.supplier_name} · ${money(item.gst_total)} GST`} meta={(item) => `${item.invoice_date} · CGST ${money(item.cgst)} · SGST ${money(item.sgst)} · IGST ${money(item.igst)}`} />
        </section>
      </div>

      <div className="tax-two-column">
        <section className="tax-section card">
          <div className="tax-section-heading"><div><h3>Tax-year report</h3><p>Monthly totals from the entries you saved here.</p></div><TrendingUp size={20} /></div>
          <div className="tax-report-legend"><span><i className="income" /> Income entered</span><span><i className="paid" /> Payments checked on records</span><span><i className="gst" /> GST on bills</span></div>
          <div className="tax-report-chart" role="img" aria-label="Monthly income, tax paid and GST amounts entered">
            {(reports?.months || []).map((month) => <div className="tax-report-month" key={`${month.year}-${month.month}`}><div className="tax-report-bars"><i className="income" style={percentageStyle(Number(month.income_entered) / maxReportValue * 100)} title={`Income entered ${money(month.income_entered)}`} /><i className="paid" style={percentageStyle(Number(month.tax_paid_checked) / maxReportValue * 100)} title={`Payments checked on records ${money(month.tax_paid_checked)}`} /><i className="gst" style={percentageStyle(Number(month.gst_on_invoices) / maxReportValue * 100)} title={`GST on bills ${money(month.gst_on_invoices)}`} /></div><small>{month.label.slice(0, 3)}</small></div>)}
          </div>
          <p className="tax-help">A blank bar means no amount was entered for that month. Only tax payments you marked checked are included. This report does not include information from outside SmartSpend.</p>
        </section>

        <section className="tax-section card">
          <div className="tax-section-heading"><div><h3>Payment dates to remember</h3><p>Advance-tax dates for Tax Year 2026–27.</p></div><Calendar size={20} /></div>
          <ul className="tax-reminder-list">{reminders.map((item) => <li key={item.due_date}><span className={`tax-reminder-dot ${item.status}`} /><div><strong>{item.title}</strong><p>{item.explanation}</p><small>{new Date(`${item.due_date}T12:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })} · {item.status === "past" ? "Date has passed" : "Coming up"}</small></div></li>)}</ul>
          <p className="tax-help">These are reminders only. SmartSpend does not pay tax or confirm whether a payment is due for your specific case.</p>
        </section>
      </div>

      <p className="tax-footer-note"><ScanLine size={15} /> Your tax details are saved to your account. Only you can open them while signed in.</p>
    </div>
  );
}

function RecordList({ items, empty, onEdit, onDelete, label, meta }) {
  if (!items?.length) return <p className="tax-record-empty">{empty}</p>;
  return <ul className="tax-record-list">{items.map((item) => <li key={item.id}><div><strong>{label(item)}</strong><small>{meta(item)}</small></div><span className="tax-record-actions"><button type="button" onClick={() => onEdit(item)} title="Edit" aria-label="Edit"><Pencil size={14} /></button><button type="button" onClick={() => onDelete(item)} title="Remove" aria-label="Remove"><Trash2 size={15} /></button></span></li>)}</ul>;
}

export default TaxPage;
