#!/bin/bash
exec bash "$(dirname "$0")/maintenance.sh" check-update "$@"
