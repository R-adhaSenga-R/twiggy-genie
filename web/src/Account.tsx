// Sign up, log in, profile and assistant tokens.
import { type FormEvent, useEffect, useState } from "react";
import { api, type Diet, type McpToken, type Me, type Options, type Profile } from "./api";
import { DIET_LABEL, Dialog, words } from "./bits";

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
        <input value={value.address_line} maxLength={200} autoComplete="street-address" onChange={(e) => set({ address_line: e.target.value })} />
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
        <p className="logo">twiggy</p>
        <h1>Say what you feel like eating.</h1>
        <p>
          Genie finds it nearby, leaves out anything you are allergic to, and orders only after you say yes.
        </p>
        <blockquote>
          “Something spicy under ₹300, in 30 minutes, no peanuts.”
        </blockquote>
      </section>
      <form onSubmit={submit}>
        <h2>{isNew ? "Create your account" : "Welcome back"}</h2>
        {ended && !isNew && <p className="notice warn">Your session has ended. Please log in again.</p>}
        {isNew && (
          <label>
            Name
            <input value={name} maxLength={80} autoComplete="name" onChange={(e) => setName(e.target.value)} />
          </label>
        )}
        <label>
          Email
          <input type="email" required value={email} autoComplete="email" onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label>
          Password
          <input
            type="password"
            required
            minLength={isNew ? 8 : undefined}
            value={password}
            autoComplete={isNew ? "new-password" : "current-password"}
            onChange={(e) => setPassword(e.target.value)}
          />
          {isNew && <small>At least 8 characters</small>}
        </label>
        {isNew && options && <ProfileFields value={profile} options={options} onChange={setProfile} />}
        {(error || loadError) && (
          <p className="notice bad" role="alert">
            {error || loadError}
          </p>
        )}
        <button className="primary" disabled={busy || (isNew && !options)}>
          {isNew ? "Create account" : "Log in"}
        </button>
        <button type="button" className="quiet" onClick={() => { setIsNew(!isNew); setError(""); }}>
          {isNew ? "I already have an account" : "Create a new account"}
        </button>
      </form>
    </main>
  );
}

function Assistants() {
  const [tokens, setTokens] = useState<McpToken[]>([]);
  const [fresh, setFresh] = useState("");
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

  return (
    <section className="assistants">
      <h3>Use Twiggy in another assistant</h3>
      <p>
        Create a token to order from Claude, Cursor or any MCP client. The same diet, allergy and confirmation rules apply there. The address is{" "}
        <code>{location.origin}/mcp</code>
      </p>
      {fresh && (
        <p className="notice good">
          Copy this token now. It is shown only once.
          <code>{fresh}</code>
          <button className="small" onClick={() => void navigator.clipboard.writeText(fresh)}>
            Copy token
          </button>
        </p>
      )}
      <ul>
        {tokens.map((t) => (
          <li key={t.id}>
            <span>
              {t.label} <small>until {new Date(t.expires_at).toLocaleDateString("en-IN")}</small>
            </span>
            <button className="small" onClick={() => void run(() => api.revokeToken(t.id))}>
              Revoke
            </button>
          </li>
        ))}
      </ul>
      {error && <p className="notice bad">{error}</p>}
      <button className="secondary" onClick={() => void run(async () => setFresh((await api.createToken("My assistant")).token))}>
        Create token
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

  return (
    <Dialog title="Your profile" onClose={onClose}>
      <p className="muted">{name ? `${name}, ${email}` : email}</p>
      {options && (
        <form onSubmit={save}>
          <ProfileFields value={profile} options={options} onChange={setProfile} />
          {error && <p className="notice bad" role="alert">{error}</p>}
          <button className="primary">Save profile</button>
        </form>
      )}
      {loadError && <p className="notice bad" role="alert">{loadError}</p>}
      <Assistants />
      {logOutError && <p className="notice bad" role="alert">You are still logged in. {logOutError}</p>}
      <button className="quiet" onClick={() => void api.logOut().catch((e: Error) => setLogOutError(e.message))}>
        Log out
      </button>
    </Dialog>
  );
}
