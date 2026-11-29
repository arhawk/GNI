import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import { EvidenceDrawer } from './EvidenceDrawer'

export type EvidenceDrawerContext = {
  title?: string
  counterEvidence?: Array<{ ref_id: string; label?: string; type?: string }>
  metricRefs?: string[]
  note?: string
}

type EvidenceContextValue = {
  openEvidence: (id: string, context?: EvidenceDrawerContext) => void
  closeEvidence: () => void
}

const EvidenceContext = createContext<EvidenceContextValue>({
  openEvidence: () => {},
  closeEvidence: () => {},
})

export function EvidenceProvider({ children }: { children: ReactNode }) {
  const [activeId, setActiveId] = useState<string | null>(null)
  const [activeContext, setActiveContext] = useState<EvidenceDrawerContext | undefined>(undefined)

  const openEvidence = useCallback((id: string, context?: EvidenceDrawerContext) => {
    if (id && id.trim()) {
      setActiveId(id.trim())
      setActiveContext(context)
    }
  }, [])
  const closeEvidence = useCallback(() => {
    setActiveId(null)
    setActiveContext(undefined)
  }, [])

  return (
    <EvidenceContext.Provider value={{ openEvidence, closeEvidence }}>
      {children}
      {activeId && (
        <EvidenceDrawer
          evidenceId={activeId}
          context={activeContext}
          onNavigateEvidence={(nextId) => setActiveId(nextId)}
          onClose={closeEvidence}
        />
      )}
    </EvidenceContext.Provider>
  )
}

export function useEvidenceDrawer() {
  return useContext(EvidenceContext)
}
