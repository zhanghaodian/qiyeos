"""文本向量化服务 - 支持密集向量和稀疏向量（BM25）"""
import re
import math
import requests
from collections import Counter

from config import Config


class EmbeddingService:
    """文本向量化服务 - 支持密集向量和稀疏向量"""

    def __init__(self):
        self.base_url = Config.LLM_BASE_URL
        self.embedder = Config.EMBEDDING_MODEL
        self.api_key = Config.LLM_API_KEY

        # BM25 参数
        self.k1 = 1.5
        self.b = 0.75

        # 词汇表
        self._vocab = {}
        self._vocab_counter = 0

        # 文档频率统计
        self._doc_freq = Counter()
        self._total_docs = 0
        self._avg_doc_len = 0

    def get_embeddings(self, texts: list[str], batch_size: int = 10) -> list[list[float]]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

        MAX_CHARS = 6000
        texts = [t[:MAX_CHARS] if len(t) > MAX_CHARS else t for t in texts]

        all_embeddings = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            data = {
                "model": self.embedder,
                "input": batch,
            }
            try:
                response = requests.post(f"{self.base_url}/embeddings", headers=headers, json=data)
                if not response.ok:
                    raise Exception(f"HTTP {response.status_code}: {response.text}")
                result = response.json()
                all_embeddings.extend([item["embedding"] for item in result["data"]])
            except Exception as e:
                raise Exception(f"嵌入 API 调用失败: {str(e)}")

        return all_embeddings

    def tokenize(self, text: str) -> list[str]:
        text = text.lower()

        tokens = []
        chinese_pattern = re.compile(r'[\u4e00-\u9fff]')
        english_pattern = re.compile(r'[a-zA-Z]+')

        i = 0
        while i < len(text):
            char = text[i]
            if chinese_pattern.match(char):
                tokens.append(char)
                i += 1
            elif english_pattern.match(char):
                match = english_pattern.match(text[i:])
                if match:
                    tokens.append(match.group())
                    i += len(match.group())
            else:
                i += 1

        return tokens

    def fit_corpus(self, texts: list[str]):
        self._total_docs = len(texts)
        total_len = 0

        for text in texts:
            tokens = self.tokenize(text)
            total_len += len(tokens)

            unique_tokens = set(tokens)
            for token in unique_tokens:
                self._doc_freq[token] += 1

                if token not in self._vocab:
                    self._vocab[token] = self._vocab_counter
                    self._vocab_counter += 1

        self._avg_doc_len = total_len / self._total_docs if self._total_docs > 0 else 1

    def get_sparse_embedding(self, text: str) -> dict:
        tokens = self.tokenize(text)
        doc_len = len(tokens)
        tf = Counter(tokens)

        sparse_vector = {}

        for token, freq in tf.items():
            if token not in self._vocab:
                self._vocab[token] = self._vocab_counter
                self._vocab_counter += 1

            idx = self._vocab[token]

            df = self._doc_freq.get(token, 0)
            if df == 0:
                idf = math.log((self._total_docs + 1) / 1)
            else:
                idf = math.log((self._total_docs - df + 0.5) / (df + 0.5) + 1)

            numerator = freq * (self.k1 + 1)
            denominator = freq + self.k1 * (1 - self.b + self.b * doc_len / max(self._avg_doc_len, 1))
            score = idf * numerator / denominator

            if score > 0:
                sparse_vector[idx] = float(score)

        return sparse_vector

    def get_sparse_embeddings(self, texts: list[str]) -> list[dict]:
        return [self.get_sparse_embedding(text) for text in texts]

    def get_all_embeddings(self, texts: list[str]) -> tuple[list[list[float]], list[dict]]:
        dense_embeddings = self.get_embeddings(texts)
        sparse_embeddings = self.get_sparse_embeddings(texts)
        return dense_embeddings, sparse_embeddings
