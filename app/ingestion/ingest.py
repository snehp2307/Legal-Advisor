import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
SOURCES = ("constitution", "bns", "crpc", "cpc", "ida", "mva", "iea", "nia")


def get_semantic_chunks(text: str, chunker) -> list[str]:
    if not text or not text.strip():
        return []
    try:
        docs = chunker.create_documents([text])
        return [doc.page_content for doc in docs if doc.page_content.strip()]
    except Exception:
        return [text]


def normalize_data(data, source):
    if source not in SOURCES:
        raise ValueError(f"Unsupported corpus: {source}")
    is_article = source == "constitution"
    legacy_fields = source in {"crpc", "iea", "nia"}
    normalized = []
    for item in data:
        number = item["article" if is_article else "section"]
        citation = f"{'Article' if is_article else 'Section'} {number}"
        normalized.append({
            "type": source,
            "id": citation,
            "title": item["section_title" if legacy_fields else "title"] or "",
            "text": item["section_desc" if legacy_fields else "description"],
        })
    return normalized


def load_corpus(directory=DATA_DIR):
    records = []
    for source in SOURCES:
        with (directory / f"{source}.json").open(encoding="utf-8") as f:
            records.extend(normalize_data(json.load(f), source))
    return records


if __name__ == "__main__":
    from qdrant_client.models import VectorParams, Distance
    from langchain_experimental.text_splitter import SemanticChunker
    from langchain_huggingface import HuggingFaceEmbeddings

    from app.models.embedding import EmbeddingModel
    from app.services.vector_store import client
    from app.utils.config import COLLECTION_NAME

    all_data = load_corpus()
    print("Loading embedding model...")
    hf_embeddings = HuggingFaceEmbeddings(
    model_name="BAAI/bge-large-en-v1.5" 
    )
    chunker = SemanticChunker(
        embeddings=hf_embeddings,
        breakpoint_threshold_type="percentile",  
        breakpoint_threshold_amount=85           
    )

    embedder = EmbeddingModel()
    processed_data = []

    print("Chunking and enriching data...")

    for i, item in enumerate(all_data):
        chunks = get_semantic_chunks(item["text"], chunker)

        for chunk in chunks:
            title = item["title"]
            enriched_text = f"passage: {item['id']}: {title + '. ' if title else ''}{chunk}"
            processed_data.append({
                "type": item["type"],
                "id": item["id"],
                "title": item["title"],
                "text": enriched_text
            })

        if i % 100 == 0:
            print(f"Chunked {i}/{len(all_data)} items...")

    texts = [item["text"] for item in processed_data]

    print(f"Total chunks to embed: {len(texts)}")
    print("Embedding data...")
    
    vectors = []
    for i in range(0, len(texts), 64):
       batch = texts[i:i + 64]
       vectors.extend(embedder.encode(batch))
       print(f"Embedded {min(i + 64, len(texts))}/{len(texts)} chunks...")

    points = [
        {
            "id": i,
            "vector": vector,
            "payload": {
                "type": item["type"],
                "id": item["id"],
                "title": item["title"],
                "text": item["text"]
            }
        }
        for i, (item, vector) in enumerate(zip(processed_data, vectors))
    ]

    client.recreate_collection(
        collection_name=COLLECTION_NAME,
        vectors_config=VectorParams(
            size=1024,
            distance=Distance.COSINE
        )
    )
    print("Collection reset complete")

    print("Uploading to Qdrant...")

    BATCH_SIZE = 100
    total_batches = (len(points) + BATCH_SIZE - 1) // BATCH_SIZE

    for i in range(0, len(points), BATCH_SIZE):
        client.upsert(
            collection_name=COLLECTION_NAME,
            points=points[i:i + BATCH_SIZE]
        )
        print(f"Inserted batch {i // BATCH_SIZE + 1}/{total_batches}")

    print("Data inserted successfully!")