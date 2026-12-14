# SPDX-FileCopyrightText: 2026 yangbobo2021
"""Exercise both file shapes against the pinned public IATA ontology with RDFLib.

No customer files, remote JSON-LD contexts, imports or external exchanges.
This covers the terms and relations used by Portfold, not OWL conformance.
"""

import argparse
import os
import sys
from hashlib import sha256
from pathlib import Path
from time import sleep
from urllib.error import URLError
from urllib.request import urlopen

import django
from rdflib import OWL, RDF, RDFS, XSD, Graph, Literal, Namespace, URIRef

BASE = "https://raw.githubusercontent.com/IATA-Cargo/ONE-Record/079490714c16ef7f73e12a6449a9f36e1cf1e06e/2026-07-standard/Data-Model/"
FILES = {
    "DM": "aa6bd816a4a88a75569a963f3b0f057edf24101a59b29cb88cf710f26bd71a61",
    "CL": "3019dd9b0f94252f702b604bcd27ca2af2c68d74e6113b32ee676700248c9c61",
}


def retrieve(name):
    for attempt in range(3):
        try:
            with urlopen(BASE + name, timeout=100) as stream:
                return stream.read(2_000_000)
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
            sleep(2**attempt)


def vocab(directory):
    result = Graph()
    for code, digest in FILES.items():
        name = f"IATA-1R-{code}-Ontology.ttl"
        if directory:
            data = (directory / name).read_bytes()
        else:
            data = retrieve(name)
        if sha256(data).hexdigest() != digest:
            raise ValueError("Check the pinned IATA release files")
        result.parse(data=data, format="turtle")
    return result


def require(value, description):
    if not value:
        raise ValueError(str(description))


def verify(definitions, cargo, data):
    g = Graph().parse(data=data, format="json-ld")
    require(len(g) > 10, "Empty graph")
    used = set()
    for subject, prop, obj in g:
        if prop == RDF.type:
            require((obj, RDF.type, OWL.Class) in definitions, obj)
            continue
        cls = g.value(subject, RDF.type, any=False)
        require(cls, subject)
        require(
            any(
                (constraint, OWL.onProperty, prop) in definitions
                for constraint in definitions.objects(cls, RDFS.subClassOf)
            ),
            (cls, prop),
        )
        target = definitions.value(prop, RDFS.range)
        if isinstance(obj, Literal):
            require((prop, RDF.type, OWL.DatatypeProperty) in definitions, prop)
            dtype = (
                target if isinstance(target, URIRef) else definitions.value(target, OWL.onDatatype)
            )
            require((obj.datatype or XSD.string) == dtype, (obj, dtype))
        else:
            require((prop, RDF.type, OWL.ObjectProperty) in definitions, prop)
            if prop == cargo.regulatedEntityIssuer:
                require(target == cargo.RegulatedEntity, prop)
            else:
                require(
                    (obj, RDF.type, target) in g or (obj, RDF.type, target) in definitions,
                    (obj, target),
                )
        used.add(prop)
    sh = g.value(predicate=RDF.type, object=cargo.Shipment, any=False)
    declaration = g.value(sh, cargo.securityDeclarations, any=False)
    require(g.value(declaration, cargo.issuedForShipment, any=False) == sh, "Declaration link")
    bill = g.value(sh, cargo.waybill, any=False)
    require(g.value(bill, cargo.shipment, any=False) == sh, "Shipment link")
    return used


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-dir", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    os.environ.update(
        PORTFOLD_ENV="test",
        PORTFOLD_DATABASE_URL="sqlite:///:memory:",
        PORTFOLD_OPENAI_API_KEY="",
        DJANGO_SETTINGS_MODULE="portfold.settings",
    )
    django.setup()
    from ops.air import one_record as profile

    definitions = vocab(args.from_dir)
    cargo = Namespace(profile.CARGO)
    props = set()
    count = 0
    for house in ("", "PF0008"):
        for status in sorted(profile.CODES):
            values = {
                key: "https://example.org/objects/" + key
                for key in profile.FIELDS
                if house or key != "master_id"
            }
            values.update(issued_on="2026-01-02T18:20:00Z", status=status)
            master = "911-00000011"
            data = profile.encoded(profile.graph(master, house, values))
            props.update(verify(definitions, cargo, data))
            require(profile.extract(data.decode(), master, house) == values, "Input round trip")
            count += 1
    print(
        f"IATA 2026-07 · {count} JSON-LD files checked · {len(props)} properties · official model and code list fingerprints verified"
    )


if __name__ == "__main__":
    main()
