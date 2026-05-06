#!/usr/bin/env bash
set -euo pipefail

# Sample runner for contacts.txt + invitation.txt based texting flow.
# Usage:
#   bash run_contacts_sample.sh
# Optional:
#   CONTACTS_FILE=contacts.txt INVITATION_FILE=invitation.txt TELEGRAM_SEND=1 TELEGRAM_ADD=1 bash run_contacts_sample.sh

CONTACTS_FILE="${CONTACTS_FILE:-contacts.txt}"
INVITATION_FILE="${INVITATION_FILE:-invitation.txt}"
GROUP_LINK="${GROUP_LINK:-${TELEGRAM_GROUP_TO_ADD:-}}"

if [[ ! -f "${CONTACTS_FILE}" ]]; then
  echo "Contacts file not found: ${CONTACTS_FILE}"
  exit 1
fi

if [[ ! -f "${INVITATION_FILE}" ]]; then
  echo "Invitation file not found: ${INVITATION_FILE}"
  exit 1
fi

MESSAGE_TEXT="$(<"${INVITATION_FILE}")"
if [[ -z "${MESSAGE_TEXT}" ]]; then
  echo "Invitation file is empty: ${INVITATION_FILE}"
  exit 1
fi

# Default to dry-run unless explicitly overridden.
export TELEGRAM_SEND="${TELEGRAM_SEND:-0}"
export TELEGRAM_ADD="${TELEGRAM_ADD:-1}"
export TELEGRAM_RATE_LIMIT_SECONDS="${TELEGRAM_RATE_LIMIT_SECONDS:-1}"
# Use a dedicated session name for contacts flow to avoid sqlite lock collisions.
export TELEGRAM_SESSION="${TELEGRAM_SESSION:-contact_texter_contacts}"

args=(
  --contacts-file "${CONTACTS_FILE}"
  --text "${MESSAGE_TEXT}"
)

if [[ -n "${GROUP_LINK}" ]]; then
  args+=(--group-link "${GROUP_LINK}")
fi

python3 send_from_contacts.py "${args[@]}"
