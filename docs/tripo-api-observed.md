# Tripo3D v3 responses — observed shape

Observed 2026-11-20 with `node --env-file-if-exists=.env scripts/tripo/inspect.ts b3e07384-ae5d-42be-9a0c-cdf6c6b1251e`
(read-only GETs; task = first live prop, `bench`, text-to-model). Types only; URL queries and the
account path segment are redacted. Concept/demo — not an official MRT Jakarta product. All operational data is simulated.

## `GET /v3/tasks/{id}`

```
code: number = 0
status: string = success            (envelope-level, besides code)
data.type: string = text_to_model
data.status: string = success
data.progress: number
data.input.pbr: boolean
data.input.prompt: string
data.input.texture: boolean
data.input.auto_size: boolean
data.input.export_uv: boolean
data.input.face_limit: number
data.input.model_version: string = v3.1-20260211
data.input.smart_low_poly: boolean
data.input.texture_quality: string
data.input.texture_version: string = v3.5-20260815
data.input.geometry_quality: string
data.input.texture_alignment: string
data.output.model_url: string (https URL https://openapi-dl.data.tripo3d.com/tcli_[redacted]/20261120/<task>/tripo_pbr_model_<task>.glb?[query redacted])
data.output.rendered_image_url: string (https URL …/legacy_mesh.webp?[query redacted])
data.output.generated_image_url: string (https URL …/text2image_<task>.jpeg?[query redacted])
data.task_id: string
data.created_at: string
data.completed_at: string
data.credits_consumed: number = 30
```

## `GET /v3/account/balance`

```
code: number = 0
status: string = success
data.balance: number = 1970
data.frozen: number = 0
```

## Compared with what the runner reads

| Runner reads (client.ts) | Observed | Match |
|---|---|---|
| envelope `code === 0` | `code: number = 0` | yes |
| `data.task_id` | `data.task_id: string` | yes |
| `data.status` | `data.status: string = success` | yes |
| `data.output.model_url` | `data.output.model_url: string` (PBR GLB) | yes |
| `data.credits_consumed` | `data.credits_consumed: number = 30` | yes |
| `data.balance`, `data.frozen` | numbers, 1970 / 0 | yes |

No client or runner change needed. Bench credits 30 in `raw/props/ledger.json` come from the real
`credits_consumed` field (present and numeric), not the estimate fallback; 2000 − 30 = 1970 balance
confirms it. Extra fields (`progress`, `input.*`, `rendered_image_url`, `generated_image_url`,
`created_at`, `completed_at`, envelope `status`) are not used.
