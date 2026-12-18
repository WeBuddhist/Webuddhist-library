# Languages API Documentation

This document provides documentation for all Languages-related endpoints in the OpenPecha API v2.

---

## Table of Contents

1. [Overview](#overview)
2. [Authentication](#authentication)
3. [Language Endpoints](#language-endpoints)
   - [List All Languages](#list-all-languages)
   - [Create New Language](#create-new-language)
   - [Delete Language](#delete-language)

---

## Overview

The Languages API provides endpoints to manage language codes and names in the OpenPecha system. Languages are used to tag texts, categories, and other content with their respective language information.

### Key Concepts

- **Language Code**: Short identifier for a language (e.g., "bo", "en", "sa", "zh")
- **Language Name**: Human-readable name for the language (e.g., "tibetan", "english")
- **Variant**: A language code followed by subtags, such as `zh-Hant` (Chinese, Traditional script) or `en-US`. A variant is created and listed like a language. Its language is the part before the first dash. A text or audio can only use a variant that has been created, and is linked to the variant's language, so filtering by `zh` also returns `zh-Hant` texts.

### Common Language Codes

| Code | Language |
|------|----------|
| `bo` | Tibetan |
| `en` | English |
| `sa` | Sanskrit |
| `zh` | Chinese |
| `hi` | Hindi |
| `ne` | Nepali |

### Base URL

```
Development: https://dev.library.webuddhist.com/api
Testing: https://testing.library.webuddhist.com/api
Production: https://library-prod.webuddhist.com/api
Local: http://127.0.0.1:8000
```

---

## Authentication

All API requests require authentication using an API key.

**Header:**
```
X-API-Key: your_api_key_here
```

---

## Language Endpoints

### List All Languages

Retrieve all available language codes from the database.

**Endpoint:**
```
GET /v2/languages
```

**Parameters:** None

**Response: 200 OK**

```json
[
  {
    "code": "bo",
    "name": "tibetan"
  },
  {
    "code": "en",
    "name": "english"
  },
  {
    "code": "sa",
    "name": "sanskrit"
  },
  {
    "code": "zh",
    "name": "chinese"
  }
]
```

**Response Structure:**
- Returns array of language objects
- Each object contains `code` and `name`
- Empty array `[]` if no languages exist

**Error Responses:**
- `401 Unauthorized`: Missing or invalid API key in deployed environments
- `500 Server Error`: Internal server error

**Example Usage:**

```bash
# Get all languages
curl -X GET "https://dev.library.webuddhist.com/api/v2/languages" \
  -H "X-API-Key: your_api_key"
```

**Use Cases:**
- Populate language selector dropdowns
- Validate language codes
- Display available languages to users
- Build language filters

---

### Create New Language

Create a new language entry in the database.

**Endpoint:**
```
POST /v2/languages
```

**Request Body:**

```json
{
  "code": "bo",
  "name": "tibetan"
}
```

**Request Schema:**

| Field | Type | Required | Constraints | Description |
|-------|------|----------|-------------|-------------|
| `code` | string | Yes | minLength: 1 | Language code (e.g., "bo", "en") or variant code (e.g., "zh-Hant") |
| `name` | string | Yes | minLength: 1 | Language name |

**Response: 201 Created**

```json
{
  "code": "bo",
  "name": "tibetan"
}
```

**Response Fields:**

| Field | Type | Description |
|-------|------|-------------|
| `code` | string | Language code |
| `name` | string | Language name |

**Error Responses:**
- `400 Bad Request`: The variant's language does not exist
- `401 Unauthorized`: Missing or invalid API key in deployed environments
- `422 Validation Error`: Missing fields, empty fields, duplicate code (ignoring case), malformed variant code, extra fields, or invalid JSON/body
- `500 Server Error`: Internal server error

**Example Usage:**

```bash
# Create Tibetan language
curl -X POST "https://dev.library.webuddhist.com/api/v2/languages" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '{
    "code": "bo",
    "name": "tibetan"
  }'

# Create English language
curl -X POST "https://dev.library.webuddhist.com/api/v2/languages" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '{
    "code": "en",
    "name": "english"
  }'

# Create Sanskrit language
curl -X POST "https://dev.library.webuddhist.com/api/v2/languages" \
  -H "X-API-Key: your_api_key" \
  -H "Content-Type: application/json" \
  -d '{
    "code": "sa",
    "name": "sanskrit"
  }'
```

**Use Cases:**
- Initialize language list
- Add support for new languages
- Set up system languages

**Developer Notes:**
- Implemented in `routers/languages.py`.
- Request model: `LanguageCreateRequest`.
- Response model: `LanguageResponse`.
- Language codes are free-form non-empty strings; the API does not enforce ISO code membership.
- A variant code must be a language code followed by subtags of letters and digits, such as `zh-Hant` or `bo-x-ewts`. Its language must exist, and its language part is stored as that language's code, so `ZH-Hant` is stored as `zh-Hant`.
- Codes are unique regardless of case: `zh-hant` cannot be created when `zh-Hant` exists.

---

### Delete Language

Delete a language only if no text or localized text references it, and a variant only if no text or audio uses it. Neither can be deleted while it has variants of its own, such as `zh-Hant` for `zh`.

**Endpoint:**
```
DELETE /v2/languages/{code}
```

**Response: 204 No Content**

No response body is returned.

**Error Responses:**
- `404 Not Found`: Language does not exist
- `409 Conflict`: Language is still referenced by `HAS_LANGUAGE` relationships or has variants, or the variant is still used by a text or audio
- `401 Unauthorized`: Missing or invalid API key in deployed environments

**Example Usage:**

```bash
curl -X DELETE "https://dev.library.webuddhist.com/api/v2/languages/hi" \
  -H "X-API-Key: your_api_key"
```

**Delete Behavior:**
- Deletes only the `Language` node.
- Does not delete any text, localized text, title, name, category, tag, or annotation data.
