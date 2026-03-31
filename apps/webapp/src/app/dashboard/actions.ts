'use server'

import { revalidatePath } from 'next/cache'
import { redirect } from 'next/navigation'

function backendBaseUrl() {
  return process.env.NEXT_PUBLIC_BACKEND_URL ?? 'http://localhost:9812'
}

function toDashboardRedirect(status: 'success' | 'error', message: string) {
  const params = new URLSearchParams({
    job_status: status,
    job_message: message,
  })
  redirect(`/dashboard?${params.toString()}`)
}

async function postJson(path: string, body?: object) {
  const response = await fetch(`${backendBaseUrl()}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  })
  let payload: unknown = null
  try {
    payload = await response.json()
  } catch {
    payload = null
  }
  if (!response.ok) {
    const detail =
      payload && typeof payload === 'object' && 'detail' in payload
        ? String((payload as { detail?: unknown }).detail ?? '')
        : `${response.status} ${response.statusText}`
    throw new Error(detail)
  }
  return payload
}

export async function runPipelineAction(formData: FormData) {
  const rawDays = String(formData.get('forecast_days') ?? '14')
  const forceRetrain = String(formData.get('force_retrain') ?? '') === 'on'
  const forecastDays = Number.parseInt(rawDays, 10)
  const safeDays = Number.isFinite(forecastDays) ? Math.min(Math.max(forecastDays, 1), 30) : 14
  const path = `/run?forecast_days=${safeDays}&force_retrain=${forceRetrain ? 'true' : 'false'}`
  try {
    await postJson(path)
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Pipeline run failed.'
    toDashboardRedirect('error', message)
  }
  revalidatePath('/dashboard')
  toDashboardRedirect('success', 'Pipeline run completed.')
}

export async function retrainAction() {
  try {
    await postJson('/retrain')
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Retrain failed.'
    toDashboardRedirect('error', message)
  }
  revalidatePath('/dashboard')
  toDashboardRedirect('success', 'Model retrain completed.')
}

export async function backfillAction(formData: FormData) {
  const rawDays = String(formData.get('days') ?? '120')
  const days = Number.parseInt(rawDays, 10)
  const safeDays = Number.isFinite(days) ? Math.min(Math.max(days, 1), 3650) : 120
  try {
    await postJson('/backfill', { days: safeDays })
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Backfill failed.'
    toDashboardRedirect('error', message)
  }
  revalidatePath('/dashboard')
  toDashboardRedirect('success', `Backfill completed for ${safeDays} days.`)
}