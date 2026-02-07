import sqlite3
import re
import networkx as nx
from config.settings import DB_PATH

def extract_names(text):
    # Basic capitalized word pattern (upgrade later with spaCy)
    return re.findall(r'\b[A-Z][a-z]+ [A-Z][a-z]+\b', text)


def build_graph():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    c.execute("SELECT content FROM documents")
    rows = c.fetchall()

    G = nx.Graph()

    for row in rows:
        names = extract_names(row[0])
        for i in range(len(names)):
            for j in range(i+1, len(names)):
                G.add_edge(names[i], names[j])

    conn.close()
    return G


def export():
    G = build_graph()
    nx.write_gexf(G, "graph_output.gexf")
    print("Graph exported to graph_output.gexf")


if __name__ == "__main__":
    export()
