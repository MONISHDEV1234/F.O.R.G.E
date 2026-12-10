import { useEffect, useState } from 'react'

const LETTERS = ['F', '.', 'O', '.', 'R', '.', 'G', '.', 'E', '.']
const SHOW_MS = 3350
const FADE_MS = 700
// Module-level flag: survives in-app navigation, resets on every page load/reload.
let playedThisLoad = false

/** Milliseconds until the intro starts fading (0 once it has played), so the next screen can fade in as it clears. */
export function splashRemainingMs(): number {
  return playedThisLoad ? 0 : SHOW_MS - 200
}

/** Full-screen FORGE intro: letters rise in one by one, then the overlay fades into the dashboard. Plays on every page load. */
export function SplashScreen() {
  const [phase, setPhase] = useState<'show' | 'fade' | 'done'>(() => (playedThisLoad ? 'done' : 'show'))

  useEffect(() => {
    if (phase === 'done') return
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    const t1 = window.setTimeout(() => setPhase('fade'), reduced ? 300 : SHOW_MS)
    const t2 = window.setTimeout(
      () => {
        setPhase('done')
        playedThisLoad = true
      },
      (reduced ? 300 : SHOW_MS) + FADE_MS,
    )
    return () => {
      window.clearTimeout(t1)
      window.clearTimeout(t2)
    }
  }, [phase === 'done']) // eslint-disable-line react-hooks/exhaustive-deps

  if (phase === 'done') return null
  return (
    <div
      aria-hidden
      data-testid="splash"
      className="forge-splash pointer-events-none fixed inset-0 z-[100] flex flex-col items-center justify-center bg-[#050505]"
      style={{ opacity: phase === 'fade' ? 0 : 1, transition: `opacity ${FADE_MS}ms ease-in-out` }}
    >
      <div className="flex items-baseline font-mono text-6xl font-bold tracking-[0.18em] text-slate-100 sm:text-8xl">
        {LETTERS.map((ch, i) => (
          <span key={i} className="forge-splash-letter" style={{ animationDelay: `${i * 130}ms` }}>
            {ch}
          </span>
        ))}
      </div>
      <div className="forge-splash-line mt-6 h-px w-64 bg-gradient-to-r from-transparent via-slate-300 to-transparent" />
      <p className="forge-splash-tag mt-5 text-xs uppercase tracking-[0.35em] text-slate-400 sm:text-sm">
        Fault Observation &amp; Real-time Gateway Engine
      </p>
    </div>
  )
}
