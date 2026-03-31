'use server'

import { redirect } from 'next/navigation'

export async function login(formData: FormData) {
  void formData
  redirect('/dashboard')
}

export async function signup(formData: FormData) {
  void formData
  redirect('/dashboard')
}