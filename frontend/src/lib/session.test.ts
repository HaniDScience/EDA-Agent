import { describe, expect, it } from 'vitest'
import { clearSession, DATASET_KEY, loadDataset, loadView, saveDataset, saveView, VIEW_KEY } from './session'

const ref = { id: 'abc', name: 'x.csv', rows: 5, columns: 2 }

describe('session storage', () => {
  it('round-trips the dataset reference', () => {
    saveDataset(ref)
    expect(loadDataset()).toEqual(ref)
  })

  it('ignores corrupt or malformed entries', () => {
    localStorage.setItem(DATASET_KEY, '{not json')
    expect(loadDataset()).toBeNull()
    localStorage.setItem(DATASET_KEY, JSON.stringify({ id: 42 }))
    expect(loadDataset()).toBeNull()
  })

  it('restores a saved view only for the same dataset', () => {
    saveView('abc', { page: 'correlations', params: { column: 'age' }, filters: [{ column: 'country', op: 'in', values: ['US'] }], sampleSize: 5000 })
    expect(loadView('abc')).toMatchObject({ page: 'correlations', params: { column: 'age' }, sampleSize: 5000 })
    expect(loadView('abc').filters).toHaveLength(1)
    expect(loadView('other')).toMatchObject({ page: 'overview', filters: [], sampleSize: null })
  })

  it('sanitises an unknown page, bad filters and bad sample size', () => {
    localStorage.setItem(VIEW_KEY, JSON.stringify({ datasetId: 'abc', page: 'nope', params: { a: 1, b: 'x' }, filters: [{ column: 'c', op: 'bogus' }, { op: 'in' }, { column: 'ok', op: 'is_null' }], sampleSize: -3 }))
    const v = loadView('abc')
    expect(v.page).toBe('overview')
    expect(v.params).toEqual({ b: 'x' })
    expect(v.filters).toEqual([{ column: 'ok', op: 'is_null' }])
    expect(v.sampleSize).toBeNull()
  })

  it('clearSession removes both keys', () => {
    saveDataset(ref); saveView('abc', { page: 'quality', params: {}, filters: [], sampleSize: null })
    clearSession()
    expect(localStorage.getItem(DATASET_KEY)).toBeNull()
    expect(localStorage.getItem(VIEW_KEY)).toBeNull()
  })
})
