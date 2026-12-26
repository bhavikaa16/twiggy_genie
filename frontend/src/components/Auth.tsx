import { useState, type FormEvent } from "react";
import { ShieldCheck, Sparkles, X } from "lucide-react";
import { login, signup, updateProfile } from "../api/client";
import type { Diet, UserProfile } from "../api/types";

const CITIES = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];
const DIETS: Array<{ value: Diet; label: string }> = [
  { value: "veg", label: "Veg" },
  { value: "jain", label: "Jain" },
  { value: "eggetarian", label: "Eggetarian" },
  { value: "nonveg", label: "Non-veg" },
];
const ALLERGENS = [
  "dairy",
  "egg",
  "gluten",
  "peanut",
  "shellfish",
  "soy",
  "tree_nut",
];

interface AuthScreenProps {
  onAuthenticated: (token: string, user: UserProfile) => void;
}

export function AuthScreen({ onAuthenticated }: AuthScreenProps) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [diet, setDiet] = useState<Diet>("veg");
  const [city, setCity] = useState("Bengaluru");
  const [address, setAddress] = useState("");
  const [budget, setBudget] = useState("800");
  const [selectedAllergens, setSelectedAllergens] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const toggleAllergen = (name: string) => {
    setSelectedAllergens((prev) =>
      prev.includes(name) ? prev.filter((a) => a !== name) : [...prev, name],
    );
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (mode === "login") {
        const res = await login(email, password);
        onAuthenticated(res.token, res.user);
      } else {
        const parsedBudget = budget.trim() ? Number(budget) : null;
        const res = await signup({
          email,
          password,
          diet,
          allergens: selectedAllergens,
          city,
          address: address.trim() || null,
          default_budget:
            parsedBudget && parsedBudget > 0 ? parsedBudget : null,
        });
        onAuthenticated(res.token, res.user);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-canvas flex items-center justify-center p-4">
      <div className="w-full max-w-md bg-white border border-stone-200 rounded-2xl shadow-sm p-6 sm:p-8">
        <div className="flex items-center gap-2.5 mb-2">
          <div className="w-10 h-10 rounded-xl bg-brand-600 text-white flex items-center justify-center shadow-sm">
            <Sparkles className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-xl font-bold tracking-tight text-stone-900">
              Twiggy Genie
            </h1>
            <p className="text-xs text-stone-500">
              Safety-first AI food ordering
            </p>
          </div>
        </div>

        <div className="flex items-center gap-1.5 text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2 my-4">
          <ShieldCheck className="w-4 h-4 shrink-0" />
          <span>Diet, allergen & budget checks are enforced in server code.</span>
        </div>

        <div className="grid grid-cols-2 bg-stone-100 p-1 rounded-xl mb-5 text-sm font-medium">
          <button
            type="button"
            onClick={() => {
              setMode("login");
              setError(null);
            }}
            className={`py-2 rounded-lg transition ${
              mode === "login"
                ? "bg-white text-stone-900 shadow-sm"
                : "text-stone-500 hover:text-stone-700"
            }`}
          >
            Log in
          </button>
          <button
            type="button"
            onClick={() => {
              setMode("signup");
              setError(null);
            }}
            className={`py-2 rounded-lg transition ${
              mode === "signup"
                ? "bg-white text-stone-900 shadow-sm"
                : "text-stone-500 hover:text-stone-700"
            }`}
          >
            Sign up
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-3.5">
          <div>
            <label className="block text-xs font-medium text-stone-700 mb-1">
              Email
            </label>
            <input
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-stone-300 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500/40 focus:border-brand-600"
              placeholder="you@example.com"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700 mb-1">
              Password
            </label>
            <input
              type="password"
              required
              minLength={mode === "signup" ? 8 : 1}
              autoComplete={
                mode === "login" ? "current-password" : "new-password"
              }
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-stone-300 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500/40 focus:border-brand-600"
              placeholder={mode === "signup" ? "Min 8 characters" : "••••••••"}
            />
          </div>

          {mode === "signup" && (
            <>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-stone-700 mb-1">
                    Diet
                  </label>
                  <select
                    value={diet}
                    onChange={(e) => setDiet(e.target.value as Diet)}
                    className="w-full px-3 py-2 rounded-lg border border-stone-300 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand-500/40"
                  >
                    {DIETS.map((d) => (
                      <option key={d.value} value={d.value}>
                        {d.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-stone-700 mb-1">
                    City
                  </label>
                  <select
                    value={city}
                    onChange={(e) => setCity(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-stone-300 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-brand-500/40"
                  >
                    {CITIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-3">
                <div className="col-span-2">
                  <label className="block text-xs font-medium text-stone-700 mb-1">
                    Delivery Address
                  </label>
                  <input
                    type="text"
                    value={address}
                    onChange={(e) => setAddress(e.target.value)}
                    placeholder="Optional (defaults to city centre)"
                    className="w-full px-3 py-2 rounded-lg border border-stone-300 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500/40"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-stone-700 mb-1">
                    Budget (₹)
                  </label>
                  <input
                    type="number"
                    min={1}
                    value={budget}
                    onChange={(e) => setBudget(e.target.value)}
                    placeholder="800"
                    className="w-full px-3 py-2 rounded-lg border border-stone-300 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500/40"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-medium text-stone-700 mb-1.5">
                  Allergens to strictly block
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {ALLERGENS.map((a) => {
                    const active = selectedAllergens.includes(a);
                    return (
                      <button
                        type="button"
                        key={a}
                        onClick={() => toggleAllergen(a)}
                        className={`px-2.5 py-1 rounded-full text-xs font-medium border transition ${
                          active
                            ? "bg-red-50 text-red-700 border-red-300"
                            : "bg-stone-50 text-stone-600 border-stone-200 hover:border-stone-300"
                        }`}
                      >
                        {a.replace("_", " ")}
                      </button>
                    );
                  })}
                </div>
              </div>
            </>
          )}

          {error && (
            <div className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={busy}
            className="w-full py-2.5 rounded-xl bg-brand-600 hover:bg-brand-700 disabled:opacity-60 text-white text-sm font-semibold transition shadow-sm"
          >
            {busy
              ? "Please wait..."
              : mode === "login"
                ? "Log in to Genie"
                : "Create Safe Profile"}
          </button>
        </form>
      </div>
    </div>
  );
}

interface ProfileModalProps {
  token: string;
  user: UserProfile;
  onClose: () => void;
  onUpdated: (user: UserProfile) => void;
  onLogout: () => void;
}

export function ProfileModal({
  token,
  user,
  onClose,
  onUpdated,
  onLogout,
}: ProfileModalProps) {
  const [diet, setDiet] = useState<Diet>(user.diet);
  const [city, setCity] = useState(user.city);
  const [address, setAddress] = useState(user.address ?? "");
  const [budget, setBudget] = useState(
    user.default_budget ? String(user.default_budget) : "",
  );
  const [allergens, setAllergens] = useState<string[]>(user.allergens);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggleAllergen = (name: string) => {
    setAllergens((prev) =>
      prev.includes(name) ? prev.filter((a) => a !== name) : [...prev, name],
    );
  };

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const parsedBudget = budget.trim() ? Number(budget) : null;
      const updated = await updateProfile(token, {
        diet,
        city,
        address: address.trim() || null,
        allergens,
        default_budget:
          parsedBudget && parsedBudget > 0 ? parsedBudget : null,
      });
      onUpdated(updated);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save profile");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-stone-900/40 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-md bg-white rounded-2xl border border-stone-200 shadow-xl p-6">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h2 className="text-base font-bold text-stone-900">
              Safety Profile & Preferences
            </h2>
            <p className="text-xs text-stone-500">{user.email ?? "Eval user"}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-stone-500 hover:bg-stone-100"
            aria-label="Close profile"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSave} className="space-y-3.5">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-stone-700 mb-1">
                Diet
              </label>
              <select
                value={diet}
                onChange={(e) => setDiet(e.target.value as Diet)}
                className="w-full px-3 py-2 rounded-lg border border-stone-300 text-sm bg-white"
              >
                {DIETS.map((d) => (
                  <option key={d.value} value={d.value}>
                    {d.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-stone-700 mb-1">
                City
              </label>
              <select
                value={city}
                onChange={(e) => setCity(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-stone-300 text-sm bg-white"
              >
                {CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700 mb-1">
              Delivery Address
            </label>
            <input
              type="text"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder="City centre fallback when empty"
              className="w-full px-3 py-2 rounded-lg border border-stone-300 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700 mb-1">
              Default Budget (₹ — triggers extra confirmation when exceeded)
            </label>
            <input
              type="number"
              min={1}
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
              placeholder="Optional"
              className="w-full px-3 py-2 rounded-lg border border-stone-300 text-sm"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-stone-700 mb-1.5">
              Blocked Allergens
            </label>
            <div className="flex flex-wrap gap-1.5">
              {ALLERGENS.map((a) => {
                const active = allergens.includes(a);
                return (
                  <button
                    type="button"
                    key={a}
                    onClick={() => toggleAllergen(a)}
                    className={`px-2.5 py-1 rounded-full text-xs font-medium border transition ${
                      active
                        ? "bg-red-50 text-red-700 border-red-300"
                        : "bg-stone-50 text-stone-600 border-stone-200 hover:border-stone-300"
                    }`}
                  >
                    {a.replace("_", " ")}
                  </button>
                );
              })}
            </div>
          </div>

          {error && (
            <div className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
              {error}
            </div>
          )}

          <div className="flex items-center justify-between pt-2">
            <button
              type="button"
              onClick={onLogout}
              className="text-xs font-medium text-red-600 hover:text-red-700"
            >
              Sign out
            </button>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={onClose}
                className="px-3.5 py-2 rounded-lg text-xs font-medium text-stone-600 hover:bg-stone-100"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="px-4 py-2 rounded-lg bg-brand-600 hover:bg-brand-700 disabled:opacity-60 text-white text-xs font-semibold"
              >
                {saving ? "Saving..." : "Save Profile"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
