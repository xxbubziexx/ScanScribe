import { useSearchParams } from 'react-router-dom'
import { EntitiesTable } from './Tables/EntitiesTable'
import { SpansTable } from './Tables/SpansTable'

export function EntityClassificationPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const mode = searchParams.get('view') === 'entities' ? 'entities' : 'spans'

  const setView = (nextView: 'spans' | 'entities', extraSpanId?: number) => {
    const next = new URLSearchParams(searchParams)
    if (nextView === 'entities') {
      next.set('view', 'entities')
      if (typeof extraSpanId === 'number') {
        next.set('span_store_id', String(extraSpanId))
      }
    } else {
      next.delete('view')
      next.delete('span_store_id')
      next.delete('export')
    }
    setSearchParams(next, { replace: true })
  }

  const modeSwitch = (
    <div
      className="inline-flex rounded-sm border border-[#273045] bg-[#0b0e17] p-0.5"
      role="group"
      aria-label="Entity Classification view mode"
    >
      <button
        type="button"
        aria-pressed={mode === 'spans'}
        onClick={() => setView('spans')}
        className={`rounded-sm px-2.5 py-1 text-[11px] font-medium transition cursor-pointer ${
          mode === 'spans'
            ? 'bg-sky-500/20 text-sky-200 border border-sky-500/35'
            : 'border border-transparent text-slate-400 hover:text-slate-200'
        }`}
      >
        By Transmission
      </button>
      <button
        type="button"
        aria-pressed={mode === 'entities'}
        onClick={() => setView('entities')}
        className={`rounded-sm px-2.5 py-1 text-[11px] font-medium transition cursor-pointer ${
          mode === 'entities'
            ? 'bg-emerald-500/20 text-emerald-200 border border-emerald-500/35'
            : 'border border-transparent text-slate-400 hover:text-slate-200'
        }`}
      >
        By Entity
      </button>
    </div>
  )

  if (mode === 'entities') {
    return (
      <EntitiesTable
        title="Entity Classification"
        subtitle="span_store · entity_observations"
        headerSlot={modeSwitch}
      />
    )
  }

  return (
    <SpansTable
      title="Entity Classification"
      subtitle="span_store · entity_observations"
      headerSlot={modeSwitch}
      onSwitchToEntities={(spanId) => setView('entities', spanId)}
    />
  )
}
