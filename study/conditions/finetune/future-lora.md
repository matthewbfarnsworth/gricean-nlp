# Future work: a fine-tuned reranker

The reranked condition makes about ten model calls per turn. A LoRA adapter on Qwen3.8-27B could do the same job in one.

Train it on the conversations participants rated well on Quantity (just right, nothing missing or unneeded, no unneeded questions or guessing), from any condition. Training on people's ratings instead of the reranker's picks means the model could do better than the reranker, not just copy it. One study day will probably give too few of these conversations, so this needs a bigger collection or a mix with the synthetic conversations already here.

This needs consent. The current consent screen covers recording conversations for a class project, not training a model. A future study would need a separate opt-in that explains this, lets people take part without agreeing to it, and lets them withdraw. Only conversations from people who opted in could be used, so none from the current study.
