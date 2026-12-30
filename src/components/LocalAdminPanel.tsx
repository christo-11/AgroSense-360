import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Pencil, Plus, RefreshCw, ShieldCheck, Trash2, Users } from "lucide-react";
import { api, ApiError, type Crop, type CropCategory, type LocalAccount, type LocalCropInput } from "../api";

const EMPTY_CROP: LocalCropInput = {
  common_name: "",
  category_id: "",
  scientific_name: "",
  temperature_min_celsius: null,
  temperature_max_celsius: null,
  rainfall_min_mm_year: null,
  rainfall_max_mm_year: null,
};

function messageOf(reason: unknown) {
  return reason instanceof ApiError ? reason.message : reason instanceof Error ? reason.message : "The admin data could not be loaded.";
}

function numericValue(value: string) {
  if (!value.trim()) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export default function LocalAdminPanel() {
  const [users, setUsers] = useState<LocalAccount[]>([]);
  const [crops, setCrops] = useState<Crop[]>([]);
  const [categories, setCategories] = useState<CropCategory[]>([]);
  const [plotCount, setPlotCount] = useState<number | null>(null);
  const [cropDraft, setCropDraft] = useState<LocalCropInput>(EMPTY_CROP);
  const [editingCropId, setEditingCropId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [nextUsers, cropPage, categoryPage, plots] = await Promise.all([
        api.localAdminUsers(),
        api.crops({ limit: 100 }),
        api.cropCategories(100),
        api.farmerPlots(),
      ]);
      setUsers(nextUsers);
      setCrops(cropPage.items);
      setCategories(categoryPage.items);
      setPlotCount(plots.length);
      setCropDraft((current) => current.category_id || !categoryPage.items[0]
        ? current
        : { ...current, category_id: categoryPage.items[0].id });
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  function updateField<K extends keyof LocalCropInput>(key: K, value: LocalCropInput[K]) {
    setCropDraft((current) => ({ ...current, [key]: value }));
  }

  async function editCrop(crop: Crop) {
    setError("");
    try {
      const profile = await api.cropProfile(crop.id);
      setCropDraft({
        common_name: crop.common_name,
        category_id: crop.category.id,
        scientific_name: crop.scientific_name ?? "",
        temperature_min_celsius: profile.temperature_min_celsius,
        temperature_max_celsius: profile.temperature_max_celsius,
        rainfall_min_mm_year: profile.rainfall_min_mm_year,
        rainfall_max_mm_year: profile.rainfall_max_mm_year,
      });
      setEditingCropId(crop.id);
    } catch (reason) {
      setError(messageOf(reason));
    }
  }

  async function saveCrop(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    try {
      if (editingCropId) await api.localUpdateCrop(editingCropId, cropDraft);
      else await api.localCreateCrop(cropDraft);
      setCropDraft({ ...EMPTY_CROP, category_id: categories[0]?.id ?? "" });
      setEditingCropId(null);
      setNotice(editingCropId ? "Crop updated in the local catalogue." : "Crop added to the local catalogue.");
      await refresh();
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  }

  async function deleteCrop(crop: Crop) {
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await api.localDeleteCrop(crop.id);
      if (editingCropId === crop.id) {
        setEditingCropId(null);
        setCropDraft({ ...EMPTY_CROP, category_id: categories[0]?.id ?? "" });
      }
      setNotice(`${crop.common_name} removed from the catalogue.`);
      await refresh();
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="local-admin">
      <div className="local-admin-stats">
        <article className="glass-card"><Users size={18} /><span>Registered users</span><strong>{users.length}</strong></article>
        <article className="glass-card"><ShieldCheck size={18} /><span>Planted plots</span><strong>{plotCount ?? "—"}</strong></article>
        <article className="glass-card"><Plus size={18} /><span>Catalogue crops</span><strong>{crops.length}</strong></article>
      </div>

      <div className="local-admin-grid">
        <section className="glass-card local-admin-section">
          <div className="local-admin-heading">
            <div><h2>{editingCropId ? "Edit catalogue crop" : "Add a catalogue crop"}</h2><p>Weather ranges are unverified references until reviewed by an agronomist.</p></div>
            <button type="button" className="button button-secondary" onClick={() => void refresh()} disabled={loading}><RefreshCw size={14} /> Refresh</button>
          </div>
          <form className="local-admin-form" onSubmit={(event) => void saveCrop(event)}>
            <label>Crop name<input required maxLength={100} value={cropDraft.common_name} onChange={(event) => updateField("common_name", event.target.value)} /></label>
            <label>Category
              <select required value={cropDraft.category_id} onChange={(event) => updateField("category_id", event.target.value)}>
                <option value="">Choose a category</option>
                {categories.map((category) => <option key={category.id} value={category.id}>{category.name}</option>)}
              </select>
            </label>
            <label>Scientific name (optional)<input maxLength={120} value={cropDraft.scientific_name ?? ""} onChange={(event) => updateField("scientific_name", event.target.value || null)} /></label>
            <div className="local-admin-range">
              <label>Temperature min °C<input type="number" step="0.1" value={cropDraft.temperature_min_celsius ?? ""} onChange={(event) => updateField("temperature_min_celsius", numericValue(event.target.value))} /></label>
              <label>Temperature max °C<input type="number" step="0.1" value={cropDraft.temperature_max_celsius ?? ""} onChange={(event) => updateField("temperature_max_celsius", numericValue(event.target.value))} /></label>
              <label>Rainfall min mm/year<input type="number" step="1" value={cropDraft.rainfall_min_mm_year ?? ""} onChange={(event) => updateField("rainfall_min_mm_year", numericValue(event.target.value))} /></label>
              <label>Rainfall max mm/year<input type="number" step="1" value={cropDraft.rainfall_max_mm_year ?? ""} onChange={(event) => updateField("rainfall_max_mm_year", numericValue(event.target.value))} /></label>
            </div>
            <div className="local-admin-actions">
              <button className="button button-primary" type="submit" disabled={saving || categories.length === 0}>{saving ? "Saving…" : editingCropId ? "Save changes" : "Add crop"}</button>
              {editingCropId && <button className="button button-secondary" type="button" onClick={() => { setEditingCropId(null); setCropDraft({ ...EMPTY_CROP, category_id: categories[0]?.id ?? "" }); }}>Cancel edit</button>}
            </div>
          </form>
          {error && <p className="local-admin-error" role="alert">{error}</p>}
          {notice && <p className="local-admin-notice" role="status">{notice}</p>}
        </section>

        <section className="glass-card local-admin-section">
          <div className="local-admin-heading"><div><h2>Registered users</h2><p>Local SQLite accounts and assigned roles.</p></div></div>
          {loading && <p className="local-admin-empty" role="status">Loading local account records…</p>}
          <div className="local-admin-table-wrap">
            <table className="local-admin-table">
              <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>District</th></tr></thead>
              <tbody>{users.map((user) => (
                <tr key={user.id}><td>{user.name}</td><td>{user.email}</td><td><span className={`local-role role-${user.role}`}>{user.role}</span></td><td>{user.district}</td></tr>
              ))}</tbody>
            </table>
          </div>
        </section>
      </div>

      <section className="glass-card local-admin-section">
        <div className="local-admin-heading"><div><h2>Kerala crop catalogue</h2><p>Changes appear immediately in the crop explorer and field picker.</p></div></div>
        {loading && <p className="local-admin-empty" role="status">Loading crop catalogue…</p>}
        <div className="local-admin-crop-list">
          {crops.map((crop) => (
            <article key={crop.id}>
              <div><strong>{crop.common_name}</strong><span>{crop.category.name} · {crop.verification_status}</span></div>
              <div className="local-admin-actions">
                <button className="button button-secondary" type="button" onClick={() => void editCrop(crop)} disabled={saving} aria-label={`Edit ${crop.common_name}`}><Pencil size={14} /> Edit</button>
                <button className="button button-secondary local-delete-button" type="button" onClick={() => void deleteCrop(crop)} disabled={saving} aria-label={`Delete ${crop.common_name}`}><Trash2 size={14} /> Delete</button>
              </div>
            </article>
          ))}
        </div>
      </section>
    </section>
  );
}
