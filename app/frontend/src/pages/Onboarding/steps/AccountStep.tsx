import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { auth } from '@/lib/api'
import { useAuth } from '@/context/AuthContext'
import { errorMessage } from '@/types/api'

interface AccountStepProps {
  claimed: boolean
  minPasswordLength: number
  onNext: () => void
}

export function AccountStep({ claimed, minPasswordLength, onNext }: AccountStepProps) {
  const { user, token, login } = useAuth()
  const queryClient = useQueryClient()

  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  if (token && user?.is_admin) {
    return (
      <div className="space-y-5">
        <div>
          <h2 className="text-lg font-semibold text-white">Station Administrator Account</h2>
          <p className="mt-1 text-sm text-slate-400">
            Your administrator session is active. Public registration is closed automatically unless enabled in{' '}
            <code className="text-slate-300">config.yml</code>.
          </p>
        </div>

        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-sm font-medium text-emerald-200">Signed in as {user.username}</p>
              <p className="text-xs text-emerald-300/80">{user.email} · Administrator</p>
            </div>
            <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-emerald-300">
              Verified
            </span>
          </div>
        </div>

        <div className="flex justify-end">
          <button type="button" onClick={onNext} className="ss-btn-primary">
            Continue to Radio Source
          </button>
        </div>
      </div>
    )
  }

  if (token && user && !user.is_admin) {
    return (
      <div className="space-y-4">
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-200">
          You are signed in as a non-admin account (<span className="font-semibold">{user.username}</span>). Station setup requires an administrator account.
        </div>
        <div className="flex justify-end">
          <Link to="/" className="ss-btn-ghost">
            Return to Dashboard
          </Link>
        </div>
      </div>
    )
  }

  if (claimed) {
    return (
      <div className="space-y-5">
        <div>
          <h2 className="text-lg font-semibold text-white">Sign in to Continue Setup</h2>
          <p className="mt-1 text-sm text-slate-400">
            This ScanScribe station already has an account. Sign in with your administrator credentials to complete setup.
          </p>
        </div>
        <form
          onSubmit={async (e) => {
            e.preventDefault()
            setError('')
            setLoading(true)
            try {
              await login(username.trim(), password, { redirect: false })
              await queryClient.invalidateQueries({ queryKey: ['onboarding-status'] })
              onNext()
            } catch (err) {
              setError(errorMessage(err, 'Sign in failed'))
            } finally {
              setLoading(false)
            }
          }}
          className="space-y-4"
        >
          <div>
            <label htmlFor="ob-login-user" className="ss-form-label">
              Username
            </label>
            <input
              id="ob-login-user"
              type="text"
              required
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="ss-input"
            />
          </div>
          <div>
            <label htmlFor="ob-login-pass" className="ss-form-label">
              Password
            </label>
            <input
              id="ob-login-pass"
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="ss-input"
            />
          </div>
          {error && <p className="ss-form-error">{error}</p>}
          <div className="flex items-center justify-between pt-2">
            <Link to="/login" className="text-xs text-slate-400 hover:text-white">
              Open standard sign-in page
            </Link>
            <button type="submit" disabled={loading} className="ss-btn-primary">
              {loading ? 'Signing in…' : 'Sign in & Continue'}
            </button>
          </div>
        </form>
      </div>
    )
  }

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-lg font-semibold text-white">Create Your Station Admin Account</h2>
        <p className="mt-1 text-sm text-slate-400">
          This first account claims administrator access. Once created, public self-registration closes automatically — you can add viewer or uploader accounts anytime in <strong className="text-slate-200">Settings → Users</strong>.
        </p>
      </div>

      <form
        onSubmit={async (e) => {
          e.preventDefault()
          setError('')
          setLoading(true)
          try {
            const cleanUser = username.trim()
            await auth.register(cleanUser, email.trim(), password)
            await login(cleanUser, password, { redirect: false })
            await queryClient.invalidateQueries({ queryKey: ['onboarding-status'] })
            await queryClient.invalidateQueries({ queryKey: ['auth-registration-status'] })
            onNext()
          } catch (err) {
            setError(errorMessage(err, 'Failed creating administrator account'))
          } finally {
            setLoading(false)
          }
        }}
        className="space-y-4"
      >
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="ob-reg-username" className="ss-form-label">
              Username
            </label>
            <input
              id="ob-reg-username"
              type="text"
              required
              autoFocus
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="ss-input"
              placeholder="admin"
            />
          </div>
          <div>
            <label htmlFor="ob-reg-email" className="ss-form-label">
              Email
            </label>
            <input
              id="ob-reg-email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="ss-input"
              placeholder="operator@local.lan"
            />
          </div>
        </div>

        <div>
          <label htmlFor="ob-reg-password" className="ss-form-label">
            Password
          </label>
          <input
            id="ob-reg-password"
            type="password"
            required
            minLength={minPasswordLength}
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="ss-input"
            placeholder={`At least ${minPasswordLength} characters`}
          />
          <p className="mt-1 text-xs text-slate-500">
            Minimum {minPasswordLength} characters. You will stay signed in after creating this account.
          </p>
        </div>

        {error && <p className="ss-form-error">{error}</p>}

        <div className="flex justify-end pt-2">
          <button type="submit" disabled={loading} className="ss-btn-primary">
            {loading ? 'Claiming Station…' : 'Create Admin & Continue'}
          </button>
        </div>
      </form>
    </div>
  )
}
