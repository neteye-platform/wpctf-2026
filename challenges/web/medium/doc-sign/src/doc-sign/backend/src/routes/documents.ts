import path from "node:path";
import express, { Request, Response, Router } from "express";
import { DataSource } from "typeorm";
import { Document } from "../entities/document";
import { PushService } from "../push";
import { User } from "../entities/user";
import { requirePermission } from "./auth";

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

function sanitizeFilename(raw: unknown): string {
  if (typeof raw !== "string") return "";
  return path.basename(raw.replace(/\\/g, "/")).replace(/[\x00-\x1f\x7f"]/g, "").trim().slice(0, 200);
}

const parseId = (req: Request): number | null =>
  /^\d+$/.test(req.params.id as string) ? Number(req.params.id) : null;

export function createDocumentsRouter(ds: DataSource, push: PushService): Router {
  const router = Router();
  const repo = ds.getRepository(Document);

  router.get("/api/employees", requirePermission(ds, "upload"), async (_req, res) => {
    const employees = await ds.getRepository(User).find({
      where: { role: "employee" },
      select: { sub: true, name: true },
      order: { name: "ASC" },
    });
    res.json({ employees });
  });

  router.get("/api/documents", requirePermission(ds, "view"), async (_req, res) => {
    const documents = await repo.find({ order: { createdAt: "DESC", id: "DESC" } });
    res.json({ documents });
  });

  router.get("/api/documents/:id/download", requirePermission(ds, "download"), async (req, res) => {
    const id = parseId(req);
    if (id === null) return void res.status(400).json({ error: "invalid id" });
    const doc = await repo
      .createQueryBuilder("d")
      .addSelect("d.content")
      .where("d.id = :id", { id })
      .getOne();
    if (!doc) return void res.status(404).json({ error: "document not found" });

    res
      .set({
        "Content-Type": "application/octet-stream",
        "Content-Disposition": `attachment; filename="${doc.filename}"; filename*=UTF-8''${encodeURIComponent(doc.filename)}`,
        "X-Content-Type-Options": "nosniff",
      })
      .send(doc.content);
  });

  router.post(
    "/api/documents",
    requirePermission(ds, "upload"),
    express.raw({ type: () => true, limit: MAX_UPLOAD_BYTES }),
    async (req: Request, res: Response) => {
      const filename = sanitizeFilename(req.query.filename);
      if (!filename) return void res.status(400).json({ error: "filename query parameter is required" });
      const content = req.body;
      if (!Buffer.isBuffer(content) || content.length === 0)
        return void res.status(400).json({ error: "empty file" });

      const user = res.locals.user as User;
      let recipientSub: string | null = null;
      if (req.query.recipient !== undefined) {
        if (typeof req.query.recipient !== "string")
          return void res.status(400).json({ error: "recipient must be a single value" });
        const recipient = await ds.getRepository(User).findOneBy({ sub: req.query.recipient });
        if (!recipient || recipient.role !== "employee")
          return void res.status(404).json({ error: "recipient is not a known employee" });
        recipientSub = recipient.sub;
      }

      const saved = await repo.save(
        repo.create({
          filename,
          content,
          size: content.length,
          signed: false,
          signedBy: null,
          signedAt: null,
          recipientSub,
          uploadedBy: user.sub,
          createdAt: new Date().toISOString(),
        }),
      );
      const { content: _omit, ...document } = saved;

      if (!recipientSub) return void res.status(201).json({ document, notifications: { sent: 0 } });

      const { sent, failures } = await push.sendToUser(recipientSub, {
        title: "New document",
        body: `${filename} was uploaded for you by ${user.name}.`,
        documentId: saved.id,
      });
      if (failures.length > 0)
        return void res.status(502).json({
          error: "file uploaded, but the push notification failed",
          document,
          notifications: { sent },
          pushErrors: failures,
        });
      res.status(201).json({ document, notifications: { sent } });
    },
  );

  router.post("/api/documents/:id/sign", requirePermission(ds, "sign"), async (req, res) => {
    const id = parseId(req);
    if (id === null) return void res.status(400).json({ error: "invalid id" });
    const user = res.locals.user as User;

    const result = await repo.update(
      { id, signed: false },
      { signed: true, signedBy: user.sub, signedAt: new Date().toISOString() },
    );
    if (result.affected === 0) {
      const exists = await repo.existsBy({ id });
      return void res
        .status(exists ? 409 : 404)
        .json({ error: exists ? "document already signed" : "document not found" });
    }
    res.json({ document: await repo.findOneByOrFail({ id }) });
  });

  return router;
}
