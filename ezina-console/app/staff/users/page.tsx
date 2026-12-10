"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { AppShell } from "@/components/AppShell";
import { Alert, Button, Card, Field, Spinner } from "@/components/ui";
import { api, ApiError, type Role } from "@/lib/api";
import { useMe } from "@/lib/useMe";

const ROLES = ["admin" as const];
const ROLE_LABEL: Record<Role, string> = { admin: "Admin", operation: "Operations", buyer: "Buyer" };

interface U {
  id: string;
  email: string;
  first_name: string;
  last_name: string;
  role: Role;
  is_active: boolean;
  email_verified: boolean;
  invite_pending: boolean;
  last_login_at: string | null;
}

export default function UsersPage() {
  const { me } = useMe(ROLES);
  const [users, setUsers] = useState<U[] | null>(null);
  const [filter, setFilter] = useState<Role | "">("operation");
  const [form, setForm] = useState({ first_name: "", last_name: "", email: "" });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api<{ items: U[] }>(`/staff/users${filter ? `?role=${filter}` : ""}`).then((d) => setUsers(d.items)), [filter]);
  useEffect(() => {
    if (me) void load();
  }, [me, load]);

  async function create(ev: FormEvent) {
    ev.preventDefault();
    const e: Record<string, string> = {};
    if (!form.first_name.trim()) e.first_name = "Required.";
    if (!form.last_name.trim()) e.last_name = "Required.";
    if (!/^\S+@\S+\.\S+$/.test(form.email.trim())) e.email = "Please enter a valid email address.";
    setErrors(e);
    if (Object.keys(e).length) return;
    setBusy(true);
    try {
      const u = await api<U>("/staff/users", { json: { ...form, email: form.email.trim() } });
      setNotice(`Operations user created. We emailed ${u.email} a link to set a password.`);
      setForm({ first_name: "", last_name: "", email: "" });
      void load();
    } catch (err) {
      const a = err instanceof ApiError ? err : new ApiError(0, "Something went wrong.");
      setErrors({ [a.field ?? "form"]: a.message });
    } finally {
      setBusy(false);
    }
  }

  async function toggle(u: U) {
    if (u.is_active && !window.confirm(`Deactivate ${u.first_name} ${u.last_name}? They will be signed out at once.`)) return;
    try {
      await api(`/staff/users/${u.id}`, { method: "PATCH", json: { is_active: !u.is_active } });
      void load();
    } catch (e) {
      setNotice(e instanceof Error ? e.message : "Something went wrong.");
    }
  }

  async function resend(u: U) {
    await api(`/staff/users/${u.id}/resend-invite`, { method: "POST" })
      .then(() => setNotice(`A new invite was sent to ${u.email}.`))
      .catch((e) => setNotice(e.message));
  }

  if (!me) return <Spinner />;
  return (
    <AppShell me={me}>
      <h1 className="font-display text-2xl font-bold text-navy">Users</h1>
      <p className="text-sm text-muted">Create operations users. They receive an email to set their password.</p>
      <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_340px]">
        <div>
          <div className="mb-3 flex gap-2">
            {(["operation", "admin", "buyer", ""] as const).map((r) => (
              <button
                key={r || "all"}
                onClick={() => setFilter(r)}
                className={`rounded-full border px-3 py-1 text-sm font-medium ${filter === r ? "border-orange-strong bg-orange-wash text-orange-ink" : "border-line bg-paper text-muted"}`}
              >
                {r ? ROLE_LABEL[r] : "All"}
              </button>
            ))}
          </div>
          {notice && (
            <div className="mb-3">
              <Alert tone="ok">{notice}</Alert>
            </div>
          )}
          <div className="overflow-x-auto rounded-[var(--radius-card)] border border-line bg-paper">
            {!users ? (
              <Spinner />
            ) : users.length === 0 ? (
              <p className="px-4 py-12 text-center text-sm text-muted">No users.</p>
            ) : (
              <table className="w-full text-left text-sm">
                <thead className="border-b border-line bg-cream text-xs tracking-wide text-muted uppercase">
                  <tr>
                    <th className="px-4 py-3 font-semibold">Name</th>
                    <th className="px-4 py-3 font-semibold">Role</th>
                    <th className="px-4 py-3 font-semibold">Status</th>
                    <th className="px-4 py-3 font-semibold">Last sign-in</th>
                    <th className="px-4 py-3" />
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id} className="border-b border-line last:border-0">
                      <td className="px-4 py-3">
                        <div className="font-semibold text-navy">
                          {u.first_name} {u.last_name}
                        </div>
                        <div className="text-xs text-muted">{u.email}</div>
                      </td>
                      <td className="px-4 py-3">{ROLE_LABEL[u.role]}</td>
                      <td className="px-4 py-3">
                        {!u.is_active ? (
                          <span className="text-bad">Deactivated</span>
                        ) : u.invite_pending ? (
                          <span className="text-warn">Invite sent</span>
                        ) : !u.email_verified ? (
                          <span className="text-warn">Email not verified</span>
                        ) : (
                          <span className="text-ok">Active</span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-muted">{u.last_login_at ? new Date(u.last_login_at).toLocaleString() : "—"}</td>
                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        {u.invite_pending && u.is_active && (
                          <button onClick={() => resend(u)} className="mr-3 text-sm font-medium text-orange-ink hover:underline">
                            Resend invite
                          </button>
                        )}
                        {u.id !== me.id && (
                          <button onClick={() => toggle(u)} className="text-sm font-medium text-orange-ink hover:underline">
                            {u.is_active ? "Deactivate" : "Reactivate"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
        <Card className="h-fit">
          <h2 className="font-semibold text-navy">New operations user</h2>
          <form onSubmit={create} noValidate className="mt-4 space-y-4">
            {errors.form && <Alert tone="bad">{errors.form}</Alert>}
            <Field label="First name" value={form.first_name} onChange={(e) => setForm({ ...form, first_name: e.target.value })} error={errors.first_name} maxLength={100} />
            <Field label="Last name" value={form.last_name} onChange={(e) => setForm({ ...form, last_name: e.target.value })} error={errors.last_name} maxLength={100} />
            <Field label="Email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} error={errors.email} />
            <Button type="submit" loading={busy} className="w-full">
              Create and send invite
            </Button>
          </form>
        </Card>
      </div>
    </AppShell>
  );
}
