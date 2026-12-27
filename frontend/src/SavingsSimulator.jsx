import { useState } from "react";
import axios from "axios";
import "./SavingsSimulator.css";

const API_URL = "http://localhost:5000/api";
const GIB = 1024 ** 3;
const STORAGE_CLASSES = [
  { value: "STANDARD", label: "S3 Standard" },
  { value: "STANDARD_IA", label: "S3 Standard-IA" },
];

const initialObjects = [
  {
    id: 1,
    key: "archive/report.zip",
    sizeGiB: "1",
    currentClass: "STANDARD",
    targetClass: "STANDARD_IA",
  },
];

function formatUsd(value) {
  if (value === null || value === undefined) return "Unavailable";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 4,
    maximumFractionDigits: 6,
  }).format(value);
}

export default function SavingsSimulator() {
  const [objects, setObjects] = useState(initialObjects);
  const [standardRate, setStandardRate] = useState("");
  const [standardIaRate, setStandardIaRate] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const updateObject = (id, field, value) => {
    setObjects((current) =>
      current.map((item) => item.id === id ? { ...item, [field]: value } : item)
    );
    setResult(null);
  };

  const addObject = () => {
    setObjects((current) => [
      ...current,
      {
        id: Date.now() + Math.random(),
        key: "",
        sizeGiB: "1",
        currentClass: "STANDARD",
        targetClass: "STANDARD_IA",
      },
    ]);
    setResult(null);
  };

  const removeObject = (id) => {
    setObjects((current) => current.filter((item) => item.id !== id));
    setResult(null);
  };

  const runSimulation = async (event) => {
    event.preventDefault();
    setError("");
    setResult(null);

    const keys = objects.map((item) => item.key.trim());
    if (objects.length === 0) {
      setError("Add at least one inventory object.");
      return;
    }
    if (keys.some((key) => !key)) {
      setError("Every object needs a key or identifier.");
      return;
    }
    if (new Set(keys).size !== keys.length) {
      setError("Object keys must be unique.");
      return;
    }
    if (objects.some((item) => item.sizeGiB === "" || !Number.isFinite(Number(item.sizeGiB)) || Number(item.sizeGiB) < 0)) {
      setError("Object sizes must be valid non-negative GiB values.");
      return;
    }
    if (
      (standardRate !== "" && (!Number.isFinite(Number(standardRate)) || Number(standardRate) < 0)) ||
      (standardIaRate !== "" && (!Number.isFinite(Number(standardIaRate)) || Number(standardIaRate) < 0))
    ) {
      setError("Storage rates must be non-negative numbers.");
      return;
    }

    const rates = {};
    if (standardRate !== "") rates.STANDARD = Number(standardRate);
    if (standardIaRate !== "") rates.STANDARD_IA = Number(standardIaRate);

    const inventory = objects.map((item) => ({
      key: item.key.trim(),
      size_bytes: Math.round(Number(item.sizeGiB) * GIB),
      storage_class: item.currentClass,
    }));
    const transitions = Object.fromEntries(
      objects
        .filter((item) => item.currentClass !== item.targetClass)
        .map((item) => [item.key.trim(), item.targetClass])
    );

    try {
      setLoading(true);
      const response = await axios.post(`${API_URL}/savings/simulate`, {
        objects: inventory,
        transitions,
        ...(Object.keys(rates).length > 0 ? { rates } : {}),
      });
      setResult(response.data.simulation);
    } catch (requestError) {
      setError(requestError.response?.data?.error || "Simulation failed. Check that the API is online.");
    } finally {
      setLoading(false);
    }
  };

  const comparison = result?.comparison;

  return (
    <section className="simulator-section">
      <div className="simulator-heading">
        <div>
          <p className="section-label">M4 · WHAT-IF ANALYSIS</p>
          <h2>S3 Savings Simulator</h2>
          <p>Model storage-class changes before making any decision. Nothing is changed in AWS.</p>
        </div>
        <span className="simulation-tag">SIMULATION ONLY</span>
      </div>

      <form onSubmit={runSimulation}>
        <div className="simulator-subheading">
          <div>
            <h3>Inventory scenario</h3>
            <p>Enter objects from an inventory snapshot and choose a hypothetical target class.</p>
          </div>
          <button type="button" className="sim-secondary-button" onClick={addObject}>+ Add object</button>
        </div>

        <div className="scenario-table-wrap">
          <table className="scenario-table">
            <thead>
              <tr>
                <th>Object key</th>
                <th>Size (GiB)</th>
                <th>Current class</th>
                <th>Proposed class</th>
                <th aria-label="Actions"></th>
              </tr>
            </thead>
            <tbody>
              {objects.map((item) => (
                <tr key={item.id}>
                  <td>
                    <input
                      aria-label="Object key"
                      value={item.key}
                      placeholder="archive/file.zip"
                      onChange={(event) => updateObject(item.id, "key", event.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      aria-label="Object size in GiB"
                      type="number"
                      min="0"
                      step="any"
                      value={item.sizeGiB}
                      onChange={(event) => updateObject(item.id, "sizeGiB", event.target.value)}
                    />
                  </td>
                  <td>
                    <select
                      aria-label="Current storage class"
                      value={item.currentClass}
                      onChange={(event) => updateObject(item.id, "currentClass", event.target.value)}
                    >
                      {STORAGE_CLASSES.map((storageClass) => (
                        <option key={storageClass.value} value={storageClass.value}>{storageClass.label}</option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <select
                      aria-label="Proposed storage class"
                      value={item.targetClass}
                      onChange={(event) => updateObject(item.id, "targetClass", event.target.value)}
                    >
                      {STORAGE_CLASSES.map((storageClass) => (
                        <option key={storageClass.value} value={storageClass.value}>{storageClass.label}</option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <button
                      type="button"
                      className="sim-remove-button"
                      aria-label={`Remove ${item.key || "object"}`}
                      onClick={() => removeObject(item.id)}
                    >×</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="rate-assumptions">
          <div>
            <h3>Pricing assumptions</h3>
            <p>Enter current regional USD per GiB-month rates. These are not fetched live.</p>
          </div>
          <label>
            <span>Standard · USD/GiB-month</span>
            <input
              type="number"
              min="0"
              step="any"
              value={standardRate}
              placeholder="e.g. 0.023"
              onChange={(event) => { setStandardRate(event.target.value); setResult(null); }}
            />
          </label>
          <label>
            <span>Standard-IA · USD/GiB-month</span>
            <input
              type="number"
              min="0"
              step="any"
              value={standardIaRate}
              placeholder="e.g. 0.0125"
              onChange={(event) => { setStandardIaRate(event.target.value); setResult(null); }}
            />
          </label>
        </div>

        <div className="simulator-actions">
          {error && <p className="simulator-error" role="alert">{error}</p>}
          <button className="primary-button" type="submit" disabled={loading}>
            {loading ? "Calculating..." : "Calculate scenario →"}
          </button>
        </div>
      </form>

      {result && (
        <div className="simulation-results" aria-live="polite">
          <div className="results-title">
            <div>
              <p className="section-label">SCENARIO RESULTS</p>
              <h3>Cost comparison</h3>
            </div>
            <span className="simulation-tag">READ-ONLY</span>
          </div>

          <div className="result-cards">
            <article className="result-card">
              <span>Current monthly cost</span>
              <strong>{formatUsd(result.current.estimated_monthly_storage_cost_usd)}</strong>
            </article>
            <article className="result-card">
              <span>Projected monthly cost</span>
              <strong>{formatUsd(result.projected.estimated_monthly_storage_cost_usd)}</strong>
            </article>
            <article className="result-card result-highlight">
              <span>Estimated monthly net savings</span>
              <strong>{formatUsd(comparison.estimated_monthly_net_savings_usd)}</strong>
              <small>{comparison.estimated_savings_percent === null ? "Percentage unavailable" : `${comparison.estimated_savings_percent}% vs current cost`}</small>
            </article>
          </div>

          <div className="class-breakdown">
            <h4>Storage-class cost breakdown</h4>
            <div className="scenario-table-wrap">
              <table className="scenario-table breakdown-table">
                <thead>
                  <tr>
                    <th>Storage class</th>
                    <th>Current objects</th>
                    <th>Current monthly cost</th>
                    <th>Projected objects</th>
                    <th>Projected monthly cost</th>
                  </tr>
                </thead>
                <tbody>
                  {Array.from(new Set([
                    ...Object.keys(result.current.storage_classes),
                    ...Object.keys(result.projected.storage_classes),
                  ])).sort().map((storageClass) => {
                    const currentClass = result.current.storage_classes[storageClass];
                    const projectedClass = result.projected.storage_classes[storageClass];
                    return (
                      <tr key={storageClass}>
                        <td>{storageClass}</td>
                        <td>{currentClass?.object_count ?? 0}</td>
                        <td>{formatUsd(currentClass?.estimated_monthly_storage_cost_usd)}</td>
                        <td>{projectedClass?.object_count ?? 0}</td>
                        <td>{formatUsd(projectedClass?.estimated_monthly_storage_cost_usd)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          <div className="result-footnote">
            <span>Annual net savings: <strong>{formatUsd(comparison.estimated_annual_net_savings_usd)}</strong></span>
            <span>{comparison.changed_object_count} proposed transition(s)</span>
          </div>

          {comparison.status !== "complete" && (
            <p className="simulator-warning">
              Some rates are missing. Add rates for every storage class used to calculate a complete comparison.
            </p>
          )}
          <p className="simulator-disclaimer">
            Estimates include storage capacity only. Retrieval, requests, transfer, minimum-duration charges,
            minimum billable sizes, replication and taxes are excluded. Validate access patterns before acting.
          </p>
        </div>
      )}
    </section>
  );
}
