import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export const money = (n: number) => '$' + n.toLocaleString('en-US')
export const bedsLabel = (b: number) => (b === 0 ? 'Studio' : `${b} bed`)
