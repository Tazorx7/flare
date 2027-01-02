import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

// Adapted from ElevenLabs UI (https://github.com/elevenlabs/ui, MIT License).
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}
