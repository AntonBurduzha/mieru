import { useEffect } from 'react'

/** Sets the tab's title for the page: "<title> · Mieru". */
export function useDocumentTitle(title: string): void {
  useEffect(() => {
    document.title = `${title} · Mieru`
  }, [title])
}
