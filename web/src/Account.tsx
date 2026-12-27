// Sign up, log in, profile and assistant tokens.
import { type FormEvent, useEffect, useState } from "react";
import { api, type Diet, type McpToken, type Me, type Options, type Profile } from "./api";
import { BrandLogo, DIET_LABEL, Dialog, GenieMark, Icon, words } from "./bits";

const NEW_PROFILE: Profile = {
  city: "Bengaluru",
  area: "City centre",
  address_line: "",
  diet: "veg",
  allergens: [],
  budget: null,
};

function useOptions() {
  const [options, setOptions] = useState<Options | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api.options().then(setOptions, (e: Error) => setError(e.message));
  }, []);
  return { options, error };
}

function ProfileFields({ value, options, onChange }: { value: Profile; options: Options; onChange: (p: Profile) => void }) {
  const set = (part: Partial<Profile>) => onChange({ ...value, ...part });
  const toggle = (name: string) =>
    set({ allergens: value.allergens.includes(name) ? value.allergens.filter((a) => a !== name) : [...value.allergens, name] });
  // Allergies that the form does not list, such as "fish". They stay visible after an untick.
  const [others, setOthers] = useState(() => value.allergens.filter((a) => !options.allergens.includes(a)));
  const [draft, setDraft] = useState("");
  const addOthers = () => {
    const names = draft.split(",").map((a) => a.trim().toLowerCase()).filter(Boolean);
    setOthers([...new Set([...others, ...names])]);
    set({ allergens: [...new Set([...value.allergens, ...names])] });
    setDraft("");
  };
  return (
    <>
      <div className="row">
        <label>
          City
          <select value={value.city} onChange={(e) => set({ city: e.target.value, area: "City centre" })}>
            {Object.keys(options.areas).map((city) => (
              <option key={city}>{city}</option>
            ))}
          </select>
        </label>
        <label>
          Area
          <select value={value.area} onChange={(e) => set({ area: e.target.value })}>
            {options.areas[value.city]?.map((area) => (
              <option key={area}>{area}</option>
            ))}
          </select>
        </label>
      </div>
      <label>
        Flat and street
        <input value={value.address_line} maxLength={200} autoComplete="street-address" placeholder="Apt 4B, MG Road" onChange={(e) => set({ address_line: e.target.value })} />
      </label>
      <fieldset>
        <legend>What do you eat?</legend>
        <div className="choices">
          {options.diets.map((diet: Diet) => (
            <label key={diet} className="choice">
              <input type="radio" name="diet" checked={value.diet === diet} onChange={() => set({ diet })} />
              {DIET_LABEL[diet]}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>Any allergies? We block these everywhere.</legend>
        <div className="choices">
          {[...options.allergens, ...others].map((name) => (
            <label key={name} className="choice">
              <input type="checkbox" checked={value.allergens.includes(name)} onChange={() => toggle(name)} />
              {words(name)}
            </label>
          ))}
        </div>
        <div className="other">
          <input
            value={draft}
            maxLength={40}
            placeholder="Another one, such as fish or sesame"
            aria-label="Another allergy"
            onChange={(e) => setDraft(e.target.value)}
            onBlur={() => draft.trim() && addOthers()}
            onKeyDown={(e) => {
              if (e.key !== "Enter") return;
              e.preventDefault(); // add the allergy, do not send the form
              if (draft.trim()) addOthers();
            }}
          />
          <button type="button" className="secondary" disabled={!draft.trim()} onClick={addOthers}>
            Add
          </button>
        </div>
        {others.length > 0 && <small>We have no ingredient data for some of these. We match them by dish name, so please check with the restaurant.</small>}
      </fieldset>
      <label>
        Usual budget for one order, in rupees (optional)
        <input
          type="number"
          min={1}
          max={100000}
          placeholder="e.g. 500"
          value={value.budget ?? ""}
          onChange={(e) => set({ budget: e.target.value ? Number(e.target.value) : null })}
        />
      </label>
    </>
  );
}

export function SignIn({ ended, onDone }: { ended: boolean; onDone: (me: Me) => void }) {
  const { options, error: loadError } = useOptions();
  const [isNew, setIsNew] = useState(!ended);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [profile, setProfile] = useState(NEW_PROFILE);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onDone(await (isNew ? api.signUp({ ...profile, name, email, password }) : api.logIn(email, password)));
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <main className="signin">
      <section className="pitch">
        <div className="pitch-glow pitch-glow-1" aria-hidden="true" />
        <div className="pitch-glow pitch-glow-2" aria-hidden="true" />
        <div className="pitch-inner">
          <BrandLogo inverted />
          <h1>Say what you feel like eating.</h1>
          <p className="pitch-copy">
            Genie finds it nearby, filters out anything you are allergic to, and places the order only after you say yes.
          </p>
          <div className="pitch-demo" aria-hidden="true">
            <div className="demo-bubble user">
              “Something spicy under ₹300, in 30 minutes, no peanuts.”
            </div>
            <div className="demo-bubble genie">
              <GenieMark size={24} />
              <div>
                <strong>Found 6 safe matches nearby</strong>
                <span>Peanut &amp; diet checks passed · Ready to preview</span>
              </div>
            </div>
          </div>
          <ul className="pitch-perks">
            <li>
              <Icon.Shield size={15} /> Hard-coded allergen guard
            </li>
            <li>
              <Icon.Sparkle size={15} /> Hindi, Hinglish &amp; English
            </li>
            <li>
              <Icon.Mic size={15} /> Voice ordering
            </li>
            <li>
              <Icon.Clock size={15} /> Live order tracking
            </li>
          </ul>
        </div>
      </section>
      <section className="auth-stage">
        <div className="auth-card">
          <div className="auth-tabs" role="tablist" aria-label="Account mode">
            <button
              type="button"
              role="tab"
              aria-selected={isNew}
              className={isNew ? "active" : ""}
              onClick={() => {
                setIsNew(true);
                setError("");
              }}
            >
              Create account
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={!isNew}
              className={!isNew ? "active" : ""}
              onClick={() => {
                setIsNew(false);
                setError("");
              }}
            >
              Log in
            </button>
          </div>
          <form onSubmit={submit}>
            <div className="auth-heading">
              <h2>{isNew ? "Start ordering safely" : "Welcome back"}</h2>
              <p className="muted">
                {isNew ? "Tell us your city, diet and allergies once." : "Sign in to continue to your kitchen & Genie chat."}
              </p>
            </div>
            {ended && !isNew && (
              <p className="notice warn">
                <Icon.Alert size={16} className="notice-icon" />
                <span>Your session has ended. Please log in again.</span>
              </p>
            )}
            {isNew && (
              <label>
                Name
                <input value={name} maxLength={80} autoComplete="name" placeholder="How should Genie greet you?" onChange={(e) => setName(e.target.value)} />
              </label>
            )}
            <label>
              Email
              <input type="email" required value={email} autoComplete="email" placeholder="you@example.com" onChange={(e) => setEmail(e.target.value)} />
            </label>
            <label>
              Password
              <input
                type="password"
                required
                minLength={isNew ? 8 : undefined}
                value={password}
                autoComplete={isNew ? "new-password" : "current-password"}
                placeholder={isNew ? "At least 8 characters" : "Enter your password"}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            {isNew && options && <ProfileFields value={profile} options={options} onChange={setProfile} />}
            {(error || loadError) && (
              <p className="notice bad" role="alert">
                <Icon.Alert size={16} className="notice-icon" />
                <span>{error || loadError}</span>
              </p>
            )}
            <button className="primary btn-lg" disabled={busy || (isNew && !options)}>
              {busy ? "Please wait…" : isNew ? "Create account" : "Log in"}
            </button>
          </form>
        </div>
      </section>
    </main>
  );
}

function Assistants() {
  const [tokens, setTokens] = useState<McpToken[]>([]);
  const [fresh, setFresh] = useState("");
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const load = () => api.tokens().then(setTokens, (e: Error) => setError(e.message));
  useEffect(() => void load(), []);

  async function run(work: () => Promise<void>) {
    setError("");
    try {
      await work();
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function copyToken() {
    void navigator.clipboard.writeText(fresh).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    });
  }

  return (
    <section className="assistants">
      <div className="assistants-head">
        <span className="assistants-icon">
          <Icon.Key size={16} />
        </span>
        <div>
          <h3>Use Twiggy in another assistant</h3>
          <p className="muted">
            Connect Claude Desktop, Cursor or any MCP client using <code>{location.origin}/mcp</code>. Every safety rule still applies.
          </p>
        </div>
      </div>
      {fresh && (
        <div className="notice good token-box">
          <span className="token-hint">Copy this token now. It is shown only once.</span>
          <code>{fresh}</code>
          <button type="button" className="small token-copy" onClick={copyToken}>
            {copied ? (
              <>
                <Icon.Check size={14} /> Copied
              </>
            ) : (
              <>
                <Icon.Copy size={14} /> Copy token
              </>
            )}
          </button>
        </div>
      )}
      {tokens.length > 0 && (
        <ul className="token-list">
          {tokens.map((t) => (
            <li key={t.id}>
              <span>
                <strong>{t.label}</strong>
                <small>Valid until {new Date(t.expires_at).toLocaleDateString("en-IN")}</small>
              </span>
              <button type="button" className="small" onClick={() => void run(() => api.revokeToken(t.id))}>
                Revoke
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && <p className="notice bad">{error}</p>}
      <button
        type="button"
        className="secondary"
        onClick={() =>
          void run(async () => {
            setCopied(false);
            setFresh((await api.createToken("My assistant")).token);
          })
        }
      >
        <Icon.Plus size={15} /> Create MCP token
      </button>
    </section>
  );
}

export function ProfileDialog({ me, onSaved, onClose }: { me: Me; onSaved: (me: Me) => void; onClose: () => void }) {
  const { options, error: loadError } = useOptions();
  const { email, name, ...initial } = me;
  const [profile, setProfile] = useState<Profile>(initial);
  const [error, setError] = useState("");
  const [logOutError, setLogOutError] = useState("");

  async function save(event: FormEvent) {
    event.preventDefault();
    try {
      onSaved(await api.saveProfile(profile));
      onClose();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const initials = (name || email || "T").trim().slice(0, 1).toUpperCase();

  return (
    <Dialog title="Your profile" onClose={onClose}>
      <div className="profile-banner">
        <span className="avatar-lg" aria-hidden="true">
          {initials}
        </span>
        <div>
          <strong>{name || "Twiggy diner"}</strong>
          <small>{email}</small>
        </div>
      </div>
      {options && (
        <form onSubmit={save}>
          <ProfileFields value={profile} options={options} onChange={setProfile} />
          {error && (
            <p className="notice bad" role="alert">
              <Icon.Alert size={16} className="notice-icon" />
              <span>{error}</span>
            </p>
          )}
          <button className="primary btn-lg">Save profile</button>
        </form>
      )}
      {loadError && <p className="notice bad" role="alert">{loadError}</p>}
      <Assistants />
      {logOutError && <p className="notice bad" role="alert">You are still logged in. {logOutError}</p>}
      <button className="quiet logout-btn" onClick={() => void api.logOut().catch((e: Error) => setLogOutError(e.message))}>
        <Icon.LogOut size={16} /> Log out
      </button>
    </Dialog>
  );
}
