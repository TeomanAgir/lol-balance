-- GÖREV 40 dilim 2 (auth_contract §2/§5.1): davet ANLIK GÖRÜNTÜSÜ.
-- Davetin kesildiği andaki Riot kimliği saklanır; önizleme ve davet e-postası
-- canlı grup verisini değil bunu gösterir. Bu migration'dan önce kesilmiş
-- davetlerde NULL kalır (önizleme o zaman güncel değere düşer).
ALTER TABLE invites ADD COLUMN riot_id TEXT;
