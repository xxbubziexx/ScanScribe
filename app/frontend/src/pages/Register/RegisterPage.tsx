import { useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useAuth } from '@/context/AuthContext'
import { auth } from '@/lib/api'
import { errorMessage } from '@/types/api'
import { ScanScribeLogo } from '@/components/ui/ScanScribeLogo'

export function RegisterPage() {
  const { token, login } = useAuth()
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const regStatusQuery = useQuery({
    queryKey: ['auth-registration-status'],
    queryFn: () => auth.registrationStatus(),
    retry: false,
    staleTime: 30_000,
  })
  const regStatus = regStatusQuery.data
  const minPasswordLen = regStatus?.min_password_length ?? 8
  const isFirstRunClaim = regStatus != null && !regStatus.claimed
  const isRegistrationClosed = regStatus != null && regStatus.claimed && !regStatus.can_register

  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  if (token) return <Navigate to="/" replace />

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      await auth.register(username, email, password)
      void queryClient.invalidateQueries({ queryKey: ['auth-registration-status'] })
      if (isFirstRunClaim) {
        await login(username, password)
        return
      }
      navigate('/login', { state: { registered: true } })
    } catch (err) {
      setError(errorMessage(err, 'Registration failed'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="ss-auth-page">
      <div
        className="ss-auth-grid"
        style={{
          backgroundImage:
            'linear-gradient(#fff 1px,transparent 1px),linear-gradient(90deg,#fff 1px,transparent 1px)',
          backgroundSize: '40px 40px',
        }}
      />

      <div className="relative w-full max-w-sm">
        <div className="ss-auth-glow" />

        <div className="ss-auth-card">
          <div className="mb-8 text-center">
            <ScanScribeLogo variant="badge" size={56} className="mx-auto mb-3" />
            <h1 className="text-2xl font-bold tracking-tight text-white">ScanScribe</h1>
            <p className="mt-1 text-sm text-gray-500">
              {isFirstRunClaim ? 'First-time station setup' : 'Create your account'}
            </p>
          </div>

          {isFirstRunClaim && (
            <div className="mb-5 rounded-lg border border-sky-500/30 bg-sky-500/10 px-3.5 py-2.5 text-xs text-sky-200">
              <p className="font-medium text-sky-100">Claim administrator access</p>
              <p className="mt-1 text-sky-200/80">
                This first account is granted administrator privileges automatically. Public registration closes once it is created.
              </p>
            </div>
          )}

          {isRegistrationClosed ? (
            <div className="space-y-4 text-center">
              <div className="rounded-lg border border-white/10 bg-white/5 px-4 py-3 text-sm text-gray-300">
                <p className="font-medium text-white">Registration is closed</p>
                <p className="mt-1 text-xs text-gray-400">
                  This ScanScribe instance has already been claimed. Sign in or ask an administrator to create an account for you.
                </p>
              </div>
              <Link to="/login" className="ss-btn-auth block text-center">
                Go to Sign in
              </Link>
            </div>
          ) : (
            <>
              <form onSubmit={handleSubmit} className="space-y-5">
                <div>
                  <label htmlFor="username" className="ss-form-label">
                    Username
                  </label>
                  <input
                    id="username"
                    type="text"
                    autoComplete="username"
                    autoFocus
                    required
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    className="ss-input"
                  />
                </div>

                <div>
                  <label htmlFor="email" className="ss-form-label">
                    Email
                  </label>
                  <input
                    id="email"
                    type="email"
                    autoComplete="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="ss-input"
                  />
                </div>

                <div>
                  <label htmlFor="password" className="ss-form-label">
                    Password
                  </label>
                  <input
                    id="password"
                    type="password"
                    autoComplete="new-password"
                    required
                    minLength={minPasswordLen}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="ss-input"
                  />
                  <p className="mt-1 text-xs text-gray-500">
                    Minimum {minPasswordLen} characters.
                  </p>
                </div>

                {error && <p className="ss-form-error">{error}</p>}

                <button type="submit" disabled={loading} className="ss-btn-auth">
                  {loading
                    ? 'Creating account…'
                    : isFirstRunClaim
                      ? 'Create admin account'
                      : 'Create account'}
                </button>
              </form>

              <p className="ss-auth-hint">
                Already have an account? <Link to="/login" className="ss-link-auth">Sign in</Link>
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
