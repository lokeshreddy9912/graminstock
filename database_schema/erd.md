# GraminStock — Entity-Relationship Diagram (reference only)

> **This is a reference document, not the schema definition.** The
> authoritative schema is the Django models under `apps/*/models.py` and
> their migrations under `apps/*/migrations/`. See
> [`README.md`](./README.md) in this folder for the full policy. If this
> diagram and the actual models ever disagree, the models are right and
> this file is stale — please fix the diagram (or open an issue), not the
> other way around.

Diagrams are split by domain to stay readable. Django's own framework
tables (`auth_group`, `auth_permission`, `django_admin_log`,
`django_content_type`, `django_migrations`, `django_session`, and the
`users_user_groups` / `users_user_user_permissions` many-to-many tables)
are omitted from all diagrams below for clarity — they exist (see
[`schema.sql`](./schema.sql) for their exact columns) and are entirely
managed by Django itself; nothing in this app defines or migrates them
directly.

## Overview — how the domains connect

```mermaid
erDiagram
    USER ||--o| CUSTOMER : "may have"
    USER ||--o| SHOPKEEPER : "may have"
    USER ||--o{ OTP_ATTEMPT : "rate-limit log"

    CUSTOMER ||--o{ ADDRESS : has
    CUSTOMER ||--o{ CART_ITEM : has
    CUSTOMER ||--o{ ORDER : places
    CUSTOMER ||--o{ STOCK_ALERT : requests
    CUSTOMER ||--o{ NOTIFICATION : "may receive"

    COUNTRY ||--o{ STATE : contains
    STATE ||--o{ DISTRICT : contains
    DISTRICT ||--o{ MANDAL : contains
    MANDAL ||--o{ PANCHAYAT : contains
    PANCHAYAT ||--o{ VILLAGE : contains
    VILLAGE ||--o{ SHOPKEEPER : "shop located in"

    SHOPKEEPER ||--o{ SHOP_PRODUCT : lists
    SHOPKEEPER ||--o{ ORDER : fulfills
    SHOPKEEPER ||--o{ OFFER : creates
    SHOPKEEPER ||--o{ OFFLINE_SALE : records
    SHOPKEEPER ||--o{ NOTIFICATION : "may receive"

    PRODUCT_CATEGORY ||--o{ PRODUCT : categorizes
    PRODUCT ||--o{ SHOP_PRODUCT : "carried as"
    PRODUCT ||--o{ ORDER_ITEM : "ordered as"
    PRODUCT ||--o{ OFFER : "may target"
    PRODUCT ||--o{ OFFLINE_SALE : "may reference"
    PRODUCT ||--o{ NOTIFICATION : "may reference"

    SHOP_PRODUCT ||--o{ CART_ITEM : "sits in"
    SHOP_PRODUCT ||--o{ STOCK_ALERT : "tracked by"

    ORDER ||--o{ ORDER_ITEM : contains
    ORDER ||--o{ NOTIFICATION : "may reference"
    OFFER ||--o{ NOTIFICATION : "may reference"
```

## Identity & roles (`apps.users`)

A person's login identity, password, and OTP-reset state live on one
`User`, keyed by mobile number. `Customer`/`Shopkeeper` are separate
*profile* tables — a `User` can have either, both, or (before completing
signup as either) neither. Role is expressed via Django Groups
("Customers" / "Shop Owners" / "Admins") plus which profile(s) exist,
not a redundant field on `User`.

```mermaid
erDiagram
    USER ||--o| CUSTOMER : "may have"
    USER ||--o| SHOPKEEPER : "may have"
    USER ||--o{ OTP_ATTEMPT : "rate-limit log"

    USER {
        bigint id PK
        varchar mobile_number UK "USERNAME_FIELD, login identity"
        varchar email
        varchar password "Django's hasher output"
        boolean is_active
        boolean is_staff
        boolean is_superuser
        datetime date_joined
        datetime last_login
        varchar reset_otp_hash "HMAC-SHA256 -- never plaintext"
        datetime reset_otp_expires_at
        smallint reset_otp_attempts
        datetime reset_otp_sent_at
    }

    OTP_ATTEMPT {
        bigint id PK
        bigint user_id FK
        varchar action "issue | verify"
        inet ip_address
        datetime created_at
    }
```

## Geography (`apps.geography`)

The approved administrative hierarchy: `Country -> State -> District ->
Mandal -> Panchayat -> Village -> Shop`. Each level FKs only to its
immediate parent (never straight to `Country`), and each `name` is
unique *within its parent* (e.g. two states can each have a "Central"
district; one state can't have two).

```mermaid
erDiagram
    COUNTRY ||--o{ STATE : contains
    STATE ||--o{ DISTRICT : contains
    DISTRICT ||--o{ MANDAL : contains
    MANDAL ||--o{ PANCHAYAT : contains
    PANCHAYAT ||--o{ VILLAGE : contains

    COUNTRY {
        bigint id PK
        varchar name UK
    }
    STATE {
        bigint id PK
        bigint country_id FK
        varchar name "unique together with country_id"
    }
    DISTRICT {
        bigint id PK
        bigint state_id FK
        varchar name "unique together with state_id"
    }
    MANDAL {
        bigint id PK
        bigint district_id FK
        varchar name "unique together with district_id"
    }
    PANCHAYAT {
        bigint id PK
        bigint mandal_id FK
        varchar name "unique together with mandal_id"
    }
    VILLAGE {
        bigint id PK
        bigint panchayat_id FK
        varchar name "unique together with panchayat_id"
    }
```

## Shops & catalogue (`apps.shops`, `apps.products`)

`Product`/`ProductCategory` are the shared, administrator-curated
catalogue — one row per distinct item, regardless of how many shops
carry it. `ShopProduct` ("Shop <- ShopProduct -> Product") is where a
shop's own price/stock/availability for a catalogue item actually lives;
shopkeepers manage their own `ShopProduct` rows, never `Product` directly.

```mermaid
erDiagram
    VILLAGE ||--o{ SHOPKEEPER : "located in"
    SHOPKEEPER ||--o{ SHOP_PRODUCT : lists
    SHOPKEEPER ||--o{ OFFER : creates
    PRODUCT_CATEGORY ||--o{ PRODUCT : categorizes
    PRODUCT ||--o{ SHOP_PRODUCT : "carried as"
    PRODUCT ||--o{ OFFER : "may target"

    SHOPKEEPER {
        bigint user_id PK "FK to users_user.id -- see note below"
        varchar owner_name
        varchar alternate_mobile_number "secondary contact, not login"
        varchar shop_name
        varchar house_number
        varchar street
        bigint village_id FK
        varchar pincode
        decimal latitude
        decimal longitude
        varchar shop_photo
        varchar shop_logo
        time opening_time
        time closing_time
        boolean delivery_available
        decimal delivery_radius_km
        boolean pickup_available
        boolean is_approved
        int last_order_number "next per-shop order number"
        datetime created_at
    }

    PRODUCT_CATEGORY {
        bigint id PK
        varchar key UK "slug, e.g. groceries"
        varchar name
        varchar name_hi
        varchar name_ta
        varchar name_te
    }

    PRODUCT {
        bigint id PK
        varchar name
        varchar name_hi
        varchar name_ta
        varchar name_te
        varchar brand
        varchar brand_hi
        varchar brand_ta
        varchar brand_te
        bigint category_id FK
        text description
        varchar photo
        datetime created_at
    }

    SHOP_PRODUCT {
        bigint id PK
        bigint shopkeeper_id FK
        bigint product_id FK
        decimal price
        int stock
        int low_stock_threshold
        boolean is_active "shopkeeper's show/hide toggle"
        boolean is_available "independent of stock, e.g. supplier delay"
        datetime availability_updated_at
        datetime created_at
    }

    OFFER {
        bigint id PK
        bigint shopkeeper_id FK
        bigint product_id FK "nullable = whole-shop offer"
        varchar title
        int discount_percent
        date start_date
        date end_date
        boolean is_active
        datetime created_at
    }
```

`SHOP_PRODUCT` has a unique constraint on `(shopkeeper_id, product_id)`
— one listing per shop per catalogue item.

## Customers, cart, orders & notifications (`apps.accounts`)

```mermaid
erDiagram
    CUSTOMER ||--o{ ADDRESS : has
    CUSTOMER ||--o{ CART_ITEM : has
    CUSTOMER ||--o{ ORDER : places
    CUSTOMER ||--o{ STOCK_ALERT : requests
    SHOP_PRODUCT ||--o{ CART_ITEM : "sits in"
    SHOP_PRODUCT ||--o{ STOCK_ALERT : "tracked by"
    SHOPKEEPER ||--o{ ORDER : fulfills
    ORDER ||--o{ ORDER_ITEM : contains
    PRODUCT ||--o{ ORDER_ITEM : "ordered as (name/price snapshotted)"
    CUSTOMER ||--o{ NOTIFICATION : "may receive"
    SHOPKEEPER ||--o{ NOTIFICATION : "may receive"
    ORDER ||--o{ NOTIFICATION : "may reference"
    OFFER ||--o{ NOTIFICATION : "may reference"
    PRODUCT ||--o{ NOTIFICATION : "may reference"

    CUSTOMER {
        bigint user_id PK "FK to users_user.id -- see note below"
        varchar name
        decimal latitude
        decimal longitude
        text address
        datetime location_updated_at
        datetime created_at
    }

    ADDRESS {
        bigint id PK
        bigint customer_id FK
        varchar label "home | work | other"
        text full_address
        decimal latitude
        decimal longitude
        boolean is_selected
        datetime created_at
    }

    CART_ITEM {
        bigint id PK
        bigint customer_id FK
        bigint shop_product_id FK
        int quantity
        datetime created_at
    }

    ORDER {
        bigint id PK
        bigint customer_id FK "PROTECTed: can't delete a Customer with order history"
        bigint shopkeeper_id FK "PROTECTed: can't delete a Shopkeeper with order history"
        int shop_order_number "per-shop display sequence, not the PK"
        varchar fulfillment_method "delivery | pickup"
        text delivery_address
        decimal delivery_latitude
        decimal delivery_longitude
        varchar payment_method "cod (only option today)"
        varchar status "placed .. delivered | cancelled"
        decimal total_amount
        datetime created_at
    }

    ORDER_ITEM {
        bigint id PK
        bigint order_id FK
        bigint product_id FK "PROTECTed: can't delete a Product with order history"
        varchar product_name "snapshot at order time"
        decimal unit_price "snapshot at order time"
        int quantity
    }

    STOCK_ALERT {
        bigint id PK
        bigint customer_id FK
        bigint shop_product_id FK
        datetime created_at
    }

    NOTIFICATION {
        bigint id PK
        varchar recipient_type "customer | shopkeeper"
        bigint customer_id FK "nullable"
        bigint shopkeeper_id FK "nullable"
        varchar notif_type
        varchar title
        varchar message
        jsonb context "structured data for re-rendering per language"
        bigint order_id FK "nullable"
        bigint offer_id FK "nullable"
        bigint product_id FK "nullable"
        boolean is_read
        datetime created_at
    }
```

`CART_ITEM` and `STOCK_ALERT` each have a unique constraint on
`(customer_id, shop_product_id)`. `ORDER` has a unique constraint on
`(shopkeeper_id, shop_order_number)` — the per-shop display sequence
never repeats within a shop.

## Offline sales (`apps.analytics`)

```mermaid
erDiagram
    SHOPKEEPER ||--o{ OFFLINE_SALE : records
    PRODUCT ||--o{ OFFLINE_SALE : "may reference"

    OFFLINE_SALE {
        bigint id PK
        bigint shopkeeper_id FK "PROTECTed: can't delete a Shopkeeper with sales history"
        bigint product_id FK "nullable, SET_NULL -- optional catalogue link"
        varchar product_name
        int quantity
        decimal unit_price
        decimal total_amount
        datetime sold_at
        varchar notes
        datetime created_at
    }
```
