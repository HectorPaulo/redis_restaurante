
CREATE TYPE rol_empleado AS ENUM ('gerente', 'cajero', 'administrador');
CREATE TYPE producto_status AS ENUM ('disponible', 'fuera_de_servicio');

CREATE TABLE empleado (
    id_empleado BIGSERIAL PRIMARY KEY,
    nombre      VARCHAR(100) NOT NULL,
    rol         rol_empleado NOT NULL,
    codigo      VARCHAR(4) NOT NULL UNIQUE,
    CONSTRAINT chk_codigo_4digitos CHECK (codigo ~ '^[0-9]{4}$')
);

CREATE TABLE producto (
    id_producto   BIGSERIAL PRIMARY KEY,
    categoria     VARCHAR(100) NOT NULL,
    nombre        VARCHAR(150) NOT NULL,
    costo         NUMERIC(10,2) NOT NULL,
    precio        NUMERIC(10,2) NOT NULL,
    descripcion   TEXT,
    img           TEXT,
    status        producto_status NOT NULL DEFAULT 'disponible'
);

CREATE TABLE orden (
    id_orden BIGSERIAL PRIMARY KEY,
    id_empleado BIGINT NOT NULL REFERENCES empleado(id_empleado),
    fecha TIMESTAMP DEFAULT NOW(),
    total NUMERIC(10,2),
    pagado NUMERIC(10,2),
    cambio NUMERIC(10,2),
    status VARCHAR(20) DEFAULT 'abierta'
);

CREATE TABLE orden_detalle (
    id_detalle BIGSERIAL PRIMARY KEY,
    id_orden BIGINT REFERENCES orden(id_orden) ON DELETE CASCADE,
    id_producto BIGINT REFERENCES producto(id_producto),
    cantidad INT NOT NULL DEFAULT 1,
    precio NUMERIC(10,2) NOT NULL,
    subtotal NUMERIC(10,2) NOT NULL
);

CREATE TABLE turno (
    id_turno BIGSERIAL PRIMARY KEY,
    id_empleado BIGINT REFERENCES empleado(id_empleado),
    fecha_inicio TIMESTAMP NOT NULL,
    fecha_fin TIMESTAMP,
    monto_inicial NUMERIC(10,2),
    total_vendido NUMERIC(10,2),
    efectivo_final NUMERIC(10,2)
);
