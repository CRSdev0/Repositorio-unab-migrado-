#!/bin/sh
set -eu
vault policy write el-asador-gateway "${VAULT_POLICY_PATH:-/demo/vault-policy.hcl}" >/dev/null
vault kv put secret/gateway \
  auth_introspection_secret="$AUTH_SECRET" inventory_secret="$INVENTORY_SECRET" \
  clients_secret="$CLIENTS_SECRET" orders_secret="$ORDERS_SECRET" \
  payments_secret="$PAYMENTS_SECRET" graphql_secret="$GRAPHQL_SECRET" >/dev/null
vault kv put secret/orders-inventory orders_inventory_secret="$ORDERS_INVENTORY_SECRET" >/dev/null
vault kv put secret/payments-orders payments_orders_secret="$PAYMENTS_ORDERS_SECRET" >/dev/null
directorio="${GATEWAY_TOKEN_DIR:-/run/gateway-secret}"
umask 077
vault token create -field=token -policy=el-asador-gateway -no-default-policy -ttl=24h > "$directorio/token.nuevo"
chmod 0444 "$directorio/token.nuevo"
mv -f "$directorio/token.nuevo" "$directorio/token"
printf '%s\n' 'Vault listo. Gateway tiene acceso de solo lectura a su ruta.'
